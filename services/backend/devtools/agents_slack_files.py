"""Bounded extraction of Slack-hosted files."""

import base64
from email import policy
from email.parser import BytesParser
from html import unescape
from io import BytesIO
from zipfile import ZipFile

from . import agents_slack, agents_slack_read

MAX_BYTES = 5_000_000
MEDIA_BYTES = 200_000_000  # audio and video: transcribed here, so only the download is big
MEDIA_SECONDS = 3600
MAX_TEXT = 12_000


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
        text = slack_email(file)
    elif url := file.get('url_private'):
        raw = agents_slack._client(conn).download(url, max_bytes=MAX_BYTES)
        text, images = extract(raw, mime, name, file.get('filetype'))
    else:
        text = 'Skipped: Slack did not provide a private download.'
    if len(text) > MAX_TEXT:
        text = text[:MAX_TEXT] + '\n(Extracted text truncated.)'
    return {
        'text': f'{agents_slack_read.OUTSIDE}\n{label}\n{text}',
        'images': images,
        'media': media,
    }


def slack_email(file):
    items = file.get('attachments') or []
    attachments = [item.get('name') or 'unnamed' for item in items[:20]]
    if len(items) > 20:
        attachments.append(f'{len(items) - 20} more omitted')
    headers = [f'{key.title()}: {file.get(key) or ""}' for key in ('from', 'to', 'subject', 'date')]
    return '\n'.join(
        [
            *headers,
            f'Attachments: {", ".join(attachments) or "none"}',
            str(file.get('plain_text') or ''),
        ]
    )


def extract(raw, mime, name, kind):
    if mime.startswith('image/'):
        return 'Image attached.', [image(raw)]
    if mime == 'application/pdf' or name.lower().endswith('.pdf'):
        from pypdf import PdfReader

        pages = PdfReader(BytesIO(raw)).pages
        text = '\n'.join((page.extract_text() or '')[:MAX_TEXT] for page in pages[:10])
        if len(pages) > 10:
            text += '\n(Pages after page 10 skipped.)'
        return text or 'No extractable text.', []
    if name.lower().endswith('.docx'):
        from llm_core import uploads

        with ZipFile(BytesIO(raw)) as archive:
            if sum(item.file_size for item in archive.infolist()) > 20_000_000:
                return 'Skipped: expanded document exceeds 20 MB.', []
        return uploads.extract('docx', name, raw, mime), []
    if kind == 'email' or mime == 'message/rfc822' or name.lower().endswith('.eml'):
        from django.utils.html import strip_tags

        message = BytesParser(policy=policy.default).parsebytes(raw)
        body = message.get_body(preferencelist=('plain', 'html'))
        content = body.get_content() if body else ''
        if body and body.get_content_type() == 'text/html':
            content = unescape(strip_tags(content))
        attachments = [
            part.get_filename() or part.get_content_type() for part in message.iter_attachments()
        ]
        meta = {key: str(message.get(key) or '') for key in ('from', 'to', 'subject', 'date')}
        return slack_email(
            {
                **meta,
                'plain_text': content,
                'attachments': [{'name': name} for name in attachments],
            }
        ), []
    if mime.startswith('text/') or name.lower().endswith(('.txt', '.md', '.csv', '.json', '.log')):
        return raw[: MAX_TEXT * 4].decode('utf-8-sig', errors='replace'), []
    return 'Skipped: unsupported file format.', []


def image(raw):
    from PIL import Image, ImageOps

    with Image.open(BytesIO(raw)) as source:
        if source.width * source.height > 20_000_000:
            raise ValueError('Skipped: image exceeds the 20 megapixel limit.')
        result = ImageOps.exif_transpose(source)
        result.thumbnail((1280, 1280))
        with BytesIO() as output:
            result.convert('RGB').save(output, format='JPEG', quality=82)
            return {'mimeType': 'image/jpeg', 'data': base64.b64encode(output.getvalue()).decode()}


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
