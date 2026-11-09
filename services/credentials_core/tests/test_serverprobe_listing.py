"""What the probe makes of a server's model list, and how long it is willing to wait.

Run from services/:
    python -m unittest credentials_core.tests.test_serverprobe_listing -v

Split from `test_serverprobe.py`, which sits at the 500-line ceiling. Hermetic, the same
way: `httpx.Client` is patched to drive real httpx through a `MockTransport`.
"""

import unittest

from .. import serverprobe
from .test_endpoint_connect import _connect, _listing, _serving

HUB_ID = 'mlx-community/Qwen3.6-35B-A3B-6bit'
#: The same weights, as the folder MLX read them from: the hub cache spelling of HUB_ID.
CACHE_PATH = '/Users/me/.local-ai/models/mlx-community--Qwen3.6-35B-A3B-6bit'
#: A model that has no hub name: a path is all the server has for it.
BARE_PATH = '/srv/models/my-finetune'


def _probe(*ids):
    with _serving(_listing(*ids)):
        return _connect()


class ASetOfWeightsListedTwiceIsOneModel(unittest.TestCase):
    """MLX's server lists what it loaded under the hub id AND under the folder it loaded it
    from. The folder is where the model is, not a second model, and it reached the Models tab
    and the chat picker as a choice -- a path from someone else's filesystem (2026-10-17)."""

    def test_the_cache_path_of_a_listed_hub_id_is_folded_into_it(self):
        self.assertEqual(_probe(HUB_ID, CACHE_PATH).models, (HUB_ID,))

    def test_the_servers_order_is_kept_and_the_hub_id_wins_wherever_it_is_listed(self):
        self.assertEqual(_probe(CACHE_PATH, 'other:7b', HUB_ID).models, ('other:7b', HUB_ID))

    def test_a_path_with_no_hub_twin_is_a_model_and_stays(self):
        """A server really can serve weights that have no hub name."""
        self.assertEqual(_probe(HUB_ID, BARE_PATH).models, (HUB_ID, BARE_PATH))

    def test_the_fold_is_the_listing_readers_and_touches_no_ordinary_list(self):
        self.assertEqual(serverprobe._fold_aliases(['a:1', 'b:2']), ('a:1', 'b:2'))
        self.assertEqual(serverprobe._fold_aliases([]), ())


class TheProbeWaitsMinutesNotSeconds(unittest.TestCase):
    """The budget was 25 s, and a thinking model on a laptop spent all of it on the probe's one
    short question: a working server refused for being slow. The clock exists to bound a
    server that never answers, so it is minutes, and the form says it is checking."""

    def test_the_whole_conversation_budget_is_at_least_ten_minutes(self):
        self.assertGreaterEqual(serverprobe.TOTAL_BUDGET_S, 600)
