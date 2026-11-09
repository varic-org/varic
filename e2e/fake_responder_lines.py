"""fake_responder.respond() as the engine's responder process: one JSON request per stdin
line, one JSON answer (or null) per stdout line."""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fake_responder import respond  # noqa: E402

for line in sys.stdin:
    if line.strip():
        print(json.dumps(respond(json.loads(line))), flush=True)
