"""Choose the Varic server for an e2e run, the way a designer does once on first run (R730).

No build points at a server, so a fresh profile opens on the panel's "Connect to your Varic
server" screen. Every script that drives the panel against the local stack chooses it here
first, straight into storage — server_choice_e2e.py is the one that proves the screen itself.

VARIC_SERVER overrides the default, the local stack's front door (it serves the app and /api/
from one origin, which is what a Varic server is).
"""

import os

SERVER = os.environ.get('VARIC_SERVER', 'http://localhost:5175').rstrip('/')


def choose_server(sw, origin=SERVER):
    sw.evaluate('async (o) => chrome.storage.local.set({varic_server: {origin: o}})', origin)
