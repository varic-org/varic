"""Uploads like any chat LLM, cloud plane (Phase 5, DECIDED 2026-09-23): both planes take
6 files × 5 MiB, the bytes land on disk under a settings-named root, the serve route hands
them back as a download, and a PDF reaches the Anthropic dialect as a native document.

DB-GATED: Django TestCases needing the Postgres `db` host.
Run: infra/scripts/backend_tests.sh devtools.tests.test_chat_attachments_upload

Same harness as test_attachments (`AttachmentChatBase`: the chat POST with `attachments`,
`_anthropic_client` faked, what was sent to the model recorded in `self.sent`).

ASSUMED: `settings.CHAT_ATTACHMENTS_ROOT` is the storage root (overridden per test to a
tempdir); the per-file cap message names "5 MB" as the orchestrator's does. Today the cloud
caps sit at 2 MiB / 2.5 MiB under Django's 4 MB `DATA_UPLOAD_MAX_MEMORY_SIZE` — the decision
keeps 6 × 5 MiB on both planes, so that ceiling moves with the cap (chat_input.py says so).
"""

import base64
import os
import shutil
import tempfile

from django.test import override_settings

from ..models import DevToolsAttachment
from .test_attachments import AttachmentChatBase

PDF_TYPE = 'application/pdf'
FIVE_MIB = 5 * 1024 * 1024


def _pdf(content: bytes) -> bytes:
    """A minimal uncompressed one-page PDF with a correct xref (twin of
    orchestrator.tests.test_chat_attach_kinds._pdf, inlined so this suite imports nothing
    from the other plane)."""
    objs = [
        b'<< /Type /Catalog /Pages 2 0 R >>',
        b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
        b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] '
        b'/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>',
        b'<< /Length ' + str(len(content)).encode() + b' >>\nstream\n' + content + b'\nendstream',
        b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
    ]
    out = bytearray(b'%PDF-1.4\n')
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f'{i} 0 obj\n'.encode() + body + b'\nendobj\n'
    xref = len(out)
    out += f'xref\n0 {len(objs) + 1}\n'.encode() + b'0000000000 65535 f \n'
    for off in offsets:
        out += f'{off:010d} 00000 n \n'.encode()
    out += f'trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode()
    return bytes(out)


PDF = _pdf(b'BT /F1 12 Tf 72 700 Td (Quarterly revenue rose) Tj ET')


def _files_under(root):
    return [os.path.join(d, f) for d, _, fs in os.walk(root) for f in fs]


class UploadBase(AttachmentChatBase):
    def setUp(self):
        super().setUp()
        self.root = tempfile.mkdtemp(prefix='chat-att-')
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self._settings = override_settings(CHAT_ATTACHMENTS_ROOT=self.root)
        self._settings.enable()
        self.addCleanup(self._settings.disable)

    @staticmethod
    def _pdf_att(raw=PDF, name='q3.pdf'):
        return {
            'kind': 'file',
            'media_type': PDF_TYPE,
            'name': name,
            'data_b64': base64.b64encode(raw).decode(),
        }

    def _detail(self, resp):
        if resp['Content-Type'].startswith('application/json'):
            return resp.json().get('detail', '')
        return resp.content.decode(errors='replace')


class UploadLandsOnDisk(UploadBase):
    def test_a_members_upload_is_written_under_the_storage_root(self):
        resp = self._chat([self._file()])
        self.assertEqual(resp.status_code, 200, resp.content)
        files = _files_under(self.root)
        self.assertEqual(len(files), 1, f'expected one file under {self.root}, found {files}')
        with open(files[0], 'rb') as fh:
            self.assertEqual(fh.read(), b'boot ok\ncrash: NullPointer\n')
        self.assertEqual(DevToolsAttachment.objects.count(), 1)

    def test_the_serve_route_hands_the_stored_bytes_back_as_a_download(self):
        # 2.5 MiB: over today's 2 MiB cloud cap, under the decided 5 MiB — and it still fits
        # the request body once base64'd, so the only thing that can refuse it is OUR cap.
        raw = PDF + b'\n%' + b'x' * (2 * 1024 * 1024 + 512 * 1024)
        resp = self._chat([self._pdf_att(raw)])
        self.assertEqual(resp.status_code, 200, self._detail(resp)[:200])
        conv_id = resp.json()['conversation_id']
        msgs = self.client.get(
            f'/api/devtools/conversations/{conv_id}/messages/?project_id={self.project.id}'
        ).json()['messages']
        [att] = [a for m in msgs for a in m['attachments']]
        served = self.client.get(att['url'])
        self.assertEqual(served.status_code, 200)
        self.assertTrue(
            served['Content-Disposition'].startswith('attachment'), served['Content-Disposition']
        )
        self.assertIn('q3.pdf', served['Content-Disposition'])
        self.assertEqual(served.content, raw)


class PdfIsAccepted(UploadBase):
    def test_a_pdf_reaches_the_anthropic_dialect_as_a_native_document_block(self):
        resp = self._chat([self._pdf_att()])
        self.assertEqual(resp.status_code, 200, self._detail(resp)[:200])
        content = self.sent[0]['messages'][-1]['content']
        self.assertEqual([b['type'] for b in content], ['text', 'document'])
        doc = content[1]
        self.assertEqual(doc['source']['type'], 'base64')
        self.assertEqual(doc['source']['media_type'], PDF_TYPE)
        self.assertEqual(base64.b64decode(doc['source']['data']), PDF)


class CapsAreSixFilesOfFiveMiB(UploadBase):
    """Same numbers as the desktop; a breach is a 400 that names the cap and writes nothing."""

    def test_a_seventh_file_is_refused_naming_six(self):
        resp = self._chat([self._file(name=f'{i}.log') for i in range(7)])
        self.assertEqual(resp.status_code, 400)
        self.assertIn('6', self._detail(resp))
        self.assertEqual(DevToolsAttachment.objects.count(), 0)
        self.assertEqual(self.sent, [])

    def test_a_file_one_byte_over_five_mib_is_refused_naming_five_mb(self):
        big = base64.b64encode(b'x' * (FIVE_MIB + 1)).decode()
        resp = self._chat([self._file(data=big, name='big.log')])
        self.assertEqual(resp.status_code, 400)
        self.assertIn('5 MB', self._detail(resp))
        self.assertEqual(DevToolsAttachment.objects.count(), 0)
        self.assertEqual(self.sent, [])
        self.assertEqual(_files_under(self.root), [])

    def test_exactly_five_mib_is_accepted(self):
        big = base64.b64encode(b'x' * FIVE_MIB).decode()
        resp = self._chat([self._file(data=big, name='big.log')])
        self.assertEqual(resp.status_code, 200, self._detail(resp)[:200])
        self.assertEqual(DevToolsAttachment.objects.count(), 1)
