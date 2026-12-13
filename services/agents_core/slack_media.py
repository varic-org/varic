"""Extract a small number of frames on the host that runs the agent."""

import base64
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory


def frames(text, media):
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        return {'text': text + ' Video frames skipped because ffmpeg is unavailable.'}
    with TemporaryDirectory() as tmp:
        source = Path(tmp, 'video')
        source.write_bytes(base64.b64decode(media, validate=True))
        target = Path(tmp, 'frame-%02d.jpg')
        try:
            subprocess.run(
                [
                    ffmpeg,
                    '-nostdin',
                    '-loglevel',
                    'error',
                    '-protocol_whitelist',
                    'file',
                    '-format_whitelist',
                    'mov,matroska,webm,avi,mpeg,mpegts',
                    '-threads',
                    '1',
                    '-max_alloc',
                    '67108864',
                    '-i',
                    str(source),
                    '-vf',
                    "select='eq(n,0)+gt(scene,0.35)',scale=960:960:force_original_aspect_ratio=decrease",
                    '-fps_mode',
                    'vfr',
                    '-frames:v',
                    '3',
                    str(target),
                ],
                check=True,
                timeout=15,
                capture_output=True,
            )
        except (OSError, subprocess.SubprocessError):
            return {
                'text': text + ' Video frames skipped because ffmpeg could not decode the file.'
            }
        images = [
            {'mimeType': 'image/jpeg', 'data': base64.b64encode(p.read_bytes()).decode()}
            for p in sorted(Path(tmp).glob('frame-*.jpg'))
        ]
    return {
        'text': text + (' Keyframes attached.' if images else ' No keyframes found.'),
        'images': images,
    }
