"""Standalone test for the per-thread stdout tee. Run: python runner/tests/test_log_capture.py"""

import io
import os
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
try:
    import main as rm  # when run from runner/
except ImportError:
    from runner import main as rm

N = 50


def test_thread_isolation():
    results: dict[str, str] = {}
    barrier = threading.Barrier(2)

    def worker(name):
        rm._tee_register()
        try:
            barrier.wait()  # force both threads to interleave their prints
            for i in range(N):
                print(f'{name}-{i}')
            results[name] = rm._tee_snapshot_reset()
        finally:
            rm._tee_unregister()

    # Redirect the tee's real stdout to a buffer so we can assert journal output.
    real_capture = io.StringIO()
    saved_real = rm._STDOUT_TEE._real
    rm._STDOUT_TEE.__dict__['_real'] = real_capture
    try:
        ta = threading.Thread(target=worker, args=('A',))
        tb = threading.Thread(target=worker, args=('B',))
        ta.start()
        tb.start()
        ta.join()
        tb.join()
    finally:
        rm._STDOUT_TEE.__dict__['_real'] = saved_real

    a_lines = [l for l in results['A'].splitlines() if l]
    b_lines = [l for l in results['B'].splitlines() if l]

    # Each thread's buffer holds exactly its own N lines, nothing from the other.
    assert a_lines == [f'A-{i}' for i in range(N)], f'A buffer wrong: {a_lines[:5]}'
    assert b_lines == [f'B-{i}' for i in range(N)], f'B buffer wrong: {b_lines[:5]}'
    assert not any(l.startswith('B-') for l in a_lines), 'A leaked B output'
    assert not any(l.startswith('A-') for l in b_lines), 'B leaked A output'

    # Real stdout saw EVERY line from both threads (interleaving allowed).
    real = real_capture.getvalue()
    for i in range(N):
        assert f'A-{i}\n' in real, f'real stdout missing A-{i}'
        assert f'B-{i}\n' in real, f'real stdout missing B-{i}'

    print('PASS')


if __name__ == '__main__':
    test_thread_isolation()
