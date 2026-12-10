"""What `e2e_desktop_chat.py` and `e2e_desktop_setup.py` share: an SSE stream that can be
dropped mid-turn, the stub CLI's notes, and "is this process gone".

Not run on its own: `e2e_desktop_backend.py` boots the server and calls into those two.
"""

import glob
import http.client
import json
import os
import socket
import subprocess
import time
import urllib.parse


class Stream:
    """One POST whose answer is read frame by frame, as the app's window reads it -- and
    can be closed under the server, as the window closing does."""

    def __init__(self, api, path, body, timeout=60):
        url = urllib.parse.urlparse(api.origin)
        self.conn = http.client.HTTPConnection(url.hostname, url.port, timeout=timeout)
        cookies = '; '.join(f'{c.name}={c.value}' for c in api.jar)
        csrf = next((c.value for c in api.jar if c.name == 'csrftoken'), '')
        self.conn.request(
            'POST',
            f'/api/devtools{path}',
            body=json.dumps(body),
            headers={
                'Content-Type': 'application/json',
                'Referer': api.origin + '/',
                'Cookie': cookies,
                'X-CSRFToken': csrf,
            },
        )
        self.resp = self.conn.getresponse()
        self.status = self.resp.status
        self.frames = []
        self.detail = ''
        self.body = {}
        if self.status != 200 or 'event-stream' not in (self.resp.getheader('Content-Type') or ''):
            raw = self.resp.read().decode('utf-8', 'replace')
            try:
                self.body = json.loads(raw)
                self.detail = self.body.get('detail', raw)
            except (ValueError, AttributeError):
                self.detail = raw[:300]

    def __iter__(self):
        return self

    def __next__(self):
        """The next frame, as a dict. Ends with the stream; a quiet stream is a timeout."""
        data = None
        while True:
            try:
                line = self.resp.readline()
            except (TimeoutError, OSError):
                raise StopIteration from None
            if not line:
                raise StopIteration
            line = line.decode('utf-8', 'replace').rstrip('\r\n')
            if line.startswith('data: '):
                data = line[6:]
            elif not line and data is not None:
                frame = json.loads(data)
                self.frames.append(frame)
                return frame

    def until(self, wanted, budget=40):
        """Read until `wanted(frame)`; that frame, or None when the stream ended first."""
        deadline = time.time() + budget
        for frame in self:
            if wanted(frame):
                return frame
            if time.time() > deadline:
                return None
        return None

    def rest(self):
        for _ in self:
            pass
        return self.frames

    def close(self):
        """Drop the connection now, whatever the server is in the middle of."""
        try:
            self.conn.sock.shutdown(socket.SHUT_RDWR)
        except (OSError, AttributeError):
            pass
        self.conn.close()


def press_setup(api, pid, body=None, timeout=90):
    """Set up, as the How to run tab presses it. The first press in a folder asks which
    branch it runs on (R744, 202 + `asks`); the person says yes to the checked-out one, and
    that answer is the press that starts the run. Returns `(stream, branch_ask or None)`."""
    path = f'/setup/capture/?project_id={pid}'
    run = Stream(api, path, body or {}, timeout=timeout)
    asks = run.body.get('asks') if isinstance(run.body, dict) else None
    ask = (
        asks[0]
        if run.status == 202 and asks and str(asks[0].get('id', '')).startswith('branch-')
        else None
    )
    if ask is None:
        return run, None
    return Stream(
        api, path, {'answer': {'id': ask['id'], 'value': ask['options'][0]}}, timeout=timeout
    ), ask


def names_its_chat(frames) -> bool:
    """A turn on this computer opens with the one frame that names its conversation, and
    nothing else in it (`chat_detach.outlive`), so a chat stopped before `done` is kept."""
    return (
        bool(frames)
        and set(frames[0]) == {'conversation_id'}
        and isinstance(frames[0]['conversation_id'], str)
    )


def shape(frames):
    """Frames as their kinds, runs of one kind folded: `status delta×12 done`."""
    out, last, n = [], None, 0
    for frame in [*frames, None]:
        kind = None if frame is None else '+'.join(sorted(frame)) if 'done' not in frame else 'done'
        if kind == last:
            n += 1
            continue
        if last is not None:
            out.append(last if n == 1 else f'{last}×N')
        last, n = kind, 1
    return ' '.join(out)


def stub_notes(stub_dir, wanted=lambda note: True):
    """What each stub CLI wrote down about how it was started, oldest first."""
    notes = []
    for path in glob.glob(os.path.join(stub_dir, '*.json')):
        try:
            with open(path) as fh:
                note = json.load(fh)
        except (OSError, ValueError):
            continue
        note['_mtime'] = os.path.getmtime(path)
        if wanted(note):
            notes.append(note)
    return sorted(notes, key=lambda n: n['_mtime'])


def wait_for(found, budget=20, every=0.1):
    deadline = time.time() + budget
    while time.time() < deadline:
        got = found()
        if got:
            return got
        time.sleep(every)
    return found()


def alive(pid) -> bool:
    """Running, as opposed to gone or a zombie waiting for its parent to collect it (which
    still answers `kill -0` and runs nothing)."""
    try:
        os.kill(int(pid), 0)
    except (ProcessLookupError, ValueError):
        return False
    except PermissionError:
        return True
    state = subprocess.run(
        ['/bin/ps', '-o', 'stat=', '-p', str(pid)], capture_output=True, text=True
    ).stdout.strip()
    return bool(state) and not state.startswith('Z')


def gone_within(pid, seconds) -> float | None:
    """Seconds until `pid` is gone, or None if it outlived the budget."""
    started = time.monotonic()
    while time.monotonic() - started < seconds:
        if not alive(pid):
            return round(time.monotonic() - started, 2)
        time.sleep(0.02)
    return None if alive(pid) else round(time.monotonic() - started, 2)


def flag(argv, name):
    for i, arg in enumerate(argv):
        if arg == name:
            return argv[i + 1]
        if arg.startswith(name + '='):
            return arg.split('=', 1)[1]
    return None
