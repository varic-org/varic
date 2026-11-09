import sys
import types
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag


class _FakeSegment:
    def __init__(self, text):
        self.text = text


class _FakeWhisperModel:
    """Stands in for faster_whisper.WhisperModel so tests never run real inference."""

    def transcribe(self, audio, *args, **kwargs):
        return ([_FakeSegment('hello '), _FakeSegment('world')], None)


class _SilentWhisperModel:
    """Whisper yields zero segments for silence / near-empty audio."""

    def transcribe(self, audio, *args, **kwargs):
        return ([], None)


class _CrashingWhisperModel:
    """Whisper (via PyAV/ffmpeg) raises on a corrupt/non-audio blob. The secret in the
    message lets us assert the 500 response does NOT leak internal error text."""

    def transcribe(self, audio, *args, **kwargs):
        raise RuntimeError('ffmpeg: Invalid data found /secret/model/path/base.en')


class TranscribeTest(TestCase):
    """POST /api/devtools/transcribe/ — the faster-whisper model is mocked (lazy import
    means the real dep isn't needed to run this)."""

    def setUp(self):
        self.user = User.objects.create_superuser('voiceuser', 'v@example.com', 'pw12345678')

    @patch('devtools.api._get_whisper_model', return_value=_FakeWhisperModel())
    def test_returns_joined_transcript(self, _mock_model):
        self.client.force_login(self.user)
        resp = self.client.post(
            '/api/devtools/transcribe/', data=b'\x1aE\xdf\xa3fake-webm', content_type='audio/webm'
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['text'], 'hello world')

    @patch('devtools.api._get_whisper_model', return_value=_FakeWhisperModel())
    def test_empty_body_returns_400(self, _mock_model):
        self.client.force_login(self.user)
        resp = self.client.post('/api/devtools/transcribe/', data=b'', content_type='audio/webm')
        self.assertEqual(resp.status_code, 400)

    @patch('devtools.api._get_whisper_model', return_value=_FakeWhisperModel())
    def test_x_voice_token_authorizes_without_session(self, _mock_model):
        # No login, but a matching X-Voice-Token gets in (the desktop path).
        with patch.dict('os.environ', {'VOICE_TOKEN': 'secret-xyz'}):
            resp = self.client.post(
                '/api/devtools/transcribe/',
                data=b'audio',
                content_type='audio/webm',
                headers={'X-Voice-Token': 'secret-xyz'},
            )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['text'], 'hello world')

    def test_no_session_and_no_token_is_rejected(self):
        # No session and no/incorrect token → rejected before the handler.
        with patch.dict('os.environ', {'VOICE_TOKEN': 'secret-xyz'}):
            resp = self.client.post(
                '/api/devtools/transcribe/', data=b'abc', content_type='audio/webm'
            )
        self.assertIn(resp.status_code, (401, 403))

    @patch('devtools.api._get_whisper_model', return_value=_SilentWhisperModel())
    def test_silence_returns_200_with_empty_text(self, _mock_model):
        # Zero segments (silence / non-speech audio) is NOT an error: the endpoint
        # returns 200 with text=''. The frontend's `if (!segment) return` relies on this
        # so a silent recording is a no-op rather than an error banner.
        self.client.force_login(self.user)
        resp = self.client.post(
            '/api/devtools/transcribe/', data=b'\x1aE\xdf\xa3silence', content_type='audio/webm'
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['text'], '')

    @patch('devtools.api._get_whisper_model', return_value=_CrashingWhisperModel())
    def test_corrupt_audio_returns_scrubbed_500(self, _mock_model):
        # A corrupt / non-audio blob makes the model raise. The endpoint must catch it,
        # return a clean 500, and NOT leak the internal exception text (paths, etc.).
        self.client.force_login(self.user)
        resp = self.client.post(
            '/api/devtools/transcribe/', data=b'not-real-audio', content_type='audio/webm'
        )
        self.assertEqual(resp.status_code, 500)
        self.assertNotIn('secret', resp.content.decode().lower())
        self.assertNotIn('ffmpeg', resp.content.decode().lower())

    @patch('devtools.api._get_whisper_model', return_value=_FakeWhisperModel())
    def test_ignores_content_type_and_decodes_body(self, _mock_model):
        # MediaRecorder may fall back to a non-opus container; the frontend still labels
        # the blob 'audio/webm'. The server does not branch on content-type — it hands the
        # raw bytes to whisper regardless — so a mismatched/odd content-type still transcribes.
        self.client.force_login(self.user)
        resp = self.client.post(
            '/api/devtools/transcribe/',
            data=b'\x1aE\xdf\xa3body',
            content_type='application/octet-stream',
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['text'], 'hello world')


@tag('desktop')
class WhereTheSpeechPackageIs(TestCase):
    """The route loads `faster_whisper` on first use. Hosted bakes it into the image; the
    desktop app does not ship it yet, and keeps the model it fetches under its data dir."""

    def setUp(self):
        from devtools.api import attachments

        self.client.force_login(User.objects.create_superuser('mic', 'm@example.com', 'pw12345678'))
        unloaded = patch.object(attachments, '_whisper_model', None)
        unloaded.start()
        self.addCleanup(unloaded.stop)
        # The desktop profile: it is the one that names where the model is kept.
        desktop = override_settings(WHISPER_MODEL_DIR='/data/whisper')
        desktop.enable()
        self.addCleanup(desktop.disable)

    def post(self):
        return self.client.post(
            '/api/devtools/transcribe/', data=b'\x1aE\xdf\xa3audio', content_type='audio/webm'
        )

    def test_without_the_package_the_answer_is_503_and_a_sentence(self):
        with patch.dict(sys.modules, {'faster_whisper': None}):  # `import` raises ImportError
            resp = self.post()
        self.assertEqual(resp.status_code, 503)
        self.assertEqual(
            resp.json()['detail'],
            'Voice input is not installed in this copy of Varic, so nothing was transcribed. '
            'Type the message instead.',
        )

    def test_with_the_package_it_transcribes_and_hosted_loads_the_model_as_before(self):
        made = []

        class WhisperModel(_FakeWhisperModel):
            def __init__(self, *args, **kwargs):
                made.append((args, kwargs))

        fake = types.SimpleNamespace(WhisperModel=WhisperModel)
        # Hosted defines no `WHISPER_MODEL_DIR`: the model is built with the same arguments.
        with (
            patch.dict(sys.modules, {'faster_whisper': fake}),
            self.settings(WHISPER_MODEL_DIR=None),
        ):
            resp = self.post()
        self.assertEqual((resp.status_code, resp.json()), (200, {'text': 'hello world'}))
        self.assertEqual(made, [(('base.en',), {'device': 'cpu', 'compute_type': 'int8'})])

    def test_a_model_that_cannot_be_loaded_is_503_and_a_sentence_without_the_reason(self):
        def offline(*_args, **_kwargs):
            raise OSError('could not reach huggingface.co /secret/cache/path')

        fake = types.SimpleNamespace(WhisperModel=offline)
        with patch.dict(sys.modules, {'faster_whisper': fake}):
            resp = self.post()
        self.assertEqual(resp.status_code, 503)
        self.assertEqual(
            resp.json()['detail'],
            'Voice input could not load its speech model, so nothing was transcribed. It is '
            'downloaded the first time: connect to the internet and try again, or type the '
            'message.',
        )
        self.assertNotIn('secret', resp.content.decode())

    def test_hosted_keeps_its_500_for_a_missing_package_and_a_model_that_will_not_load(self):
        def offline(*_args, **_kwargs):
            raise OSError('could not reach huggingface.co /secret/cache/path')

        for module in (None, types.SimpleNamespace(WhisperModel=offline)):
            with (
                self.subTest(module=module),
                patch.dict(sys.modules, {'faster_whisper': module}),
                self.settings(WHISPER_MODEL_DIR=None),
                self.assertLogs('varic.devtools', level='ERROR') as logged,
            ):
                resp = self.post()
            self.assertEqual(
                (resp.status_code, resp.content), (500, b'{"detail": "Transcription failed"}')
            )
            self.assertIn('transcribe failed', logged.output[0])

    def test_the_desktop_profile_keeps_the_model_under_its_data_dir(self):
        from devtools.api import attachments

        made = []
        fake = types.SimpleNamespace(WhisperModel=lambda *a, **kw: made.append(kw))
        with (
            patch.dict(sys.modules, {'faster_whisper': fake}),
            override_settings(WHISPER_MODEL_DIR='/data/whisper'),
        ):
            attachments._get_whisper_model()
        self.assertEqual(made[0]['download_root'], '/data/whisper')
