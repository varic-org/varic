"""What a file a chat app hands the agent says: text extracted within bounds, an image cut down to
a frame the model can see, and the untrusted label around it. Channel-neutral; a leaf."""

import base64
from email import policy
from email.parser import BytesParser
from html import unescape
from io import BytesIO
from zipfile import ZipFile

MAX_BYTES = 5_000_000
MAX_TEXT = 12_000


def framed(outside, label, text, images=(), media=None) -> dict:
    """A read tool's answer: the untrusted marker, what the file is, and its text, cut to MAX_TEXT."""
    if len(text) > MAX_TEXT:
        text = text[:MAX_TEXT] + '\n(Extracted text truncated.)'
    return {'text': f'{outside}\n{label}\n{text}', 'images': list(images), 'media': media}


def email_text(file):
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
        return email_text(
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
