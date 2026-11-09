import collections
import json
import os
import queue
import signal
import subprocess
import threading

ENV_PASS = {'PATH', 'SYSTEMROOT', 'WINDIR', 'COMSPEC', 'PATHEXT', 'TEMP', 'TMP', 'HOME',
            'USERPROFILE', 'APPDATA', 'LOCALAPPDATA', 'LANG', 'LC_ALL'}  # fmt: skip
FLAGS = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0


def base_env():
    return {k: v for k, v in os.environ.items() if k.upper() in ENV_PASS}


def kill_tree(process):
    try:
        if os.name == 'nt':
            subprocess.run(['taskkill', '/T', '/F', '/PID', str(process.pid)],
                           capture_output=True, timeout=10, creationflags=FLAGS)  # fmt: skip
        else:
            os.killpg(process.pid, signal.SIGKILL)
    except (OSError, subprocess.TimeoutExpired):
        pass
    if process.poll() is None:
        process.kill()


class Proc:
    def __init__(self, argv, env, cwd):
        self.process = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        creationflags=FLAGS,
                                        start_new_session=os.name != 'nt')  # fmt: skip
        self.events = queue.Queue()
        self.stderr = collections.deque(maxlen=20)
        threading.Thread(target=self._read, daemon=True).start()
        self._err = threading.Thread(target=self._read_stderr, daemon=True)
        self._err.start()

    def _read_stderr(self):
        for line in self.process.stderr:
            if line.strip():
                self.stderr.append(line.decode(errors='replace').strip())

    def last_error(self):
        try:
            self.process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass
        self._err.join(timeout=1)
        return self.stderr[-1] if self.stderr else ''

    def _read(self):
        for line in self.process.stdout:
            try:
                self.events.put(json.loads(line))
            except ValueError:
                pass  # CLIs print the odd non-JSON line (warnings); skip it
        self.events.put(None)

    def send(self, cmd):
        self.process.stdin.write(json.dumps(cmd).encode() + b'\n')
        self.process.stdin.flush()

    def close_stdin(self):
        self.process.stdin.close()

    def close(self, abort_cmd=None):
        if abort_cmd and self.process.poll() is None:
            try:
                self.send(abort_cmd)
                self.process.wait(timeout=2)
            except (OSError, ValueError, subprocess.TimeoutExpired):
                pass
        if self.process.poll() is None:
            kill_tree(self.process)
        self.process.wait(timeout=5)
        for pipe in (self.process.stdin, self.process.stdout, self.process.stderr):
            if not pipe.closed:
                pipe.close()
