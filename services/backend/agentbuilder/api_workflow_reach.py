"""Whether a server at an address answers, and with how many tools — asked before a save.

The by-address form calls this for a preset that takes no credential (CubeAPM, which the
customer runs on their own network): a row saved for a server Varic cannot reach reads
"Saved" and then fails on the first step that asks it, so the form asks first and says why.
The dial is the runtime's own (`llm_core.sources.build`), judged by the same address guard
every step uses (`credentials_core.sources.guard`, R797's allowlist included), so "reached"
here means a step would reach it too.

THE PATH SAYS `connections/address/reach` — two segments, so `/connections/{conn_id}/` never
takes it — and never `mcp` (`mcp_word.test.mjs`).
"""

from credentials_core.sources import guard
from devtools import local_box
from llm_core.sources import build, caps

from .api_workflow_ns import aw
from .api_workflow_schemas import ReachIn, ReachOut

router = aw.router


def reach(url, dial=None):
    """`{'reached', 'tools', 'reason'}` for the server at `url`, dialled with no headers."""
    url = (url or '').strip()
    if not url.lower().startswith(('https://', 'http://')):
        return {'reached': False, 'tools': 0, 'reason': 'That is not an http(s) address.'}
    source = {'id': 'reach', 'name': 'server', 'transport': 'http', 'url': url,
              'auth': {'mode': 'headers', 'headers': {}}}  # fmt: skip
    kept, refused = guard([source], private_ok=local_box.on_this_computer())
    if refused:
        return {'reached': False, 'tools': 0, 'reason': refused[0]['reason']}
    runtime = build(kept, caps({}), lambda _event: None, **({'dial': dial} if dial else {}))
    try:
        dropped = runtime.unreached()
        if dropped:
            return {'reached': False, 'tools': 0, 'reason': dropped[0]['reason']}
        return {'reached': True, 'tools': len(runtime.tools()), 'reason': ''}
    finally:
        runtime.close()


@router.post('/connections/address/reach/', response=ReachOut)
def connection_reach(request, data: ReachIn):
    return reach(data.url)
