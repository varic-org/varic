"""Bounded extraction of Slack-hosted files."""

import base64
from io import BytesIO

from . import agents_slack, agents_slack_read
from .chat_files import MAX_BYTES, email_text, extract, framed

MEDIA_BYTES = 200_000_000  # audio and video: transcribed here, so only the download is big
MEDIA_SECONDS = 3600


def read(conn, file_id, joined):
    file = agents_slack._api(conn, 'files.info', file=file_id)['file']
    channels = set(file.get('channels') or []) | set(file.get('groups') or [])
    channels.update(file.get('ims') or [])
    for shares in (file.get('shares') or {}).values():
        channels.update(shares)
    if not channels.intersection(joined):
        raise ValueError('Slack file is not shared in a conversation the app belongs to.')
    name = file.get('name') or file.get('title') or file_id
    mime = file.get('mimetype') or ''
    size = file.get('size') or 0
    label = f'{name} ({mime or file.get("filetype") or "unknown type"}, {size} bytes)'
    text, images, media = '', [], None
    if mime.startswith(('video/', 'audio/')):
        text, media = read_media(conn, file, mime, size)
    elif size > MAX_BYTES:
        text = 'Skipped: exceeds the 5 MB download limit.'
    elif file.get('filetype') == 'email' and file.get('plain_text') is not None:
        text = email_text(file)
    elif url := file.get('url_private'):
        raw = agents_slack._client(conn).download(url, max_bytes=MAX_BYTES)
        text, images = extract(raw, mime, name, file.get('filetype'))
    else:
        text = 'Skipped: Slack did not provide a private download.'
    return framed(agents_slack_read.OUTSIDE, label, text, images, media)


def read_media(conn, file, mime, size):
    duration = file.get('duration_ms')
    text = f'Duration in milliseconds: {duration or "unknown"}.'
    if size > MEDIA_BYTES or not file.get('url_private'):
        return text + ' Media skipped because it exceeds 200 MB or has no private download.', None
    try:
        raw = agents_slack._client(conn).download(file['url_private'], max_bytes=MEDIA_BYTES)
    except Exception:
        return text + ' Media skipped because the private download was unavailable.', None
    transcript = media_transcript(raw, duration)
    # Keyframes are cut on the agent's host, so only a small video is sent there.
    small = mime.startswith('video/') and len(raw) <= MAX_BYTES
    media = base64.b64encode(raw).decode() if small else None
    if mime.startswith('video/') and not small:
        transcript += ' Keyframes skipped: video exceeds 5 MB.'
    return f'{text}\n{transcript}', media


def media_transcript(raw, duration):
    from .api.attachments import _get_whisper_model

    if not isinstance(duration, (int, float)) or not 0 < duration <= MEDIA_SECONDS * 1000:
        return 'Transcription skipped: duration is unknown or exceeds one hour.'
    try:
        segments, _ = _get_whisper_model().transcribe(
            BytesIO(raw), clip_timestamps=f'0,{MEDIA_SECONDS}'
        )
        return 'Transcript: ' + (
            ''.join(segment.text for segment in segments).strip() or '(no speech detected)'
        )
    except ImportError:
        return 'Transcription unavailable in this Varic installation.'
    except Exception:
        return 'Transcription unavailable for this media file.'
