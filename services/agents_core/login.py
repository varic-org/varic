import json
import re
from dataclasses import dataclass, field

ENV = {
    'anthropic': 'ANTHROPIC_API_KEY',
    'openai': 'OPENAI_API_KEY',
    'google': 'GEMINI_API_KEY',
    'openrouter': 'OPENROUTER_API_KEY',
}
_SECRET = re.compile(r'token|key', re.I)


@dataclass
class Login:
    harness: str
    provider: str
    env: dict = field(default_factory=dict)
    files: dict = field(default_factory=dict)
    #: Where the model is reached when not the vendor itself: Varic's relay off this computer.
    base_url: str = ''

    @property
    def secrets(self):
        found = [*self.env.values()]
        for text in self.files.values():
            try:
                found += _named(json.loads(text), False)
            except ValueError:
                found.append(text)
        return [s for s in found if isinstance(s, str) and len(s) >= 8]


def _named(value, secret):
    if isinstance(value, dict):
        return [s for k, v in value.items() for s in _named(v, secret or _SECRET.search(k))]
    if isinstance(value, list):
        return [s for v in value for s in _named(v, secret)]
    return [value] if secret and isinstance(value, str) and not value.startswith('$') else []


def harness_for(provider):
    return {'anthropic': 'claude', 'openai': 'codex'}.get(provider, 'pi')


#: Said wherever a run is refused for having no model.
NO_MODEL = "No model chosen yet: pick one in the agent's settings (Model)."


def check_model(harness, model):
    """A turn never starts without a model somebody picked, on any harness."""
    if not model:
        raise ValueError(NO_MODEL)


def from_key(provider, key, base_url=''):
    """`base_url`: the vendor reached elsewhere (a job token on Varic's relay, R435)."""
    harness = harness_for(provider)
    env = {ENV.get(provider, f'{provider.upper().replace("-", "_")}_API_KEY'): key}
    files = {}
    if base_url and harness == 'claude':
        env['ANTHROPIC_BASE_URL'] = base_url
    elif base_url and harness == 'pi':
        files['models.json'] = json.dumps({'providers': {provider: {'baseUrl': base_url}}})
    return Login(harness, provider, env, files, base_url)


#: pi's API for each wire Varic detects on a connection (`serverprobe.WIRE_*`): agents run on
#: BOTH (H1, Ashwani 2026-10-18 "we are supporting both").
PI_API = {'messages': 'anthropic-messages', 'chat-completions': 'openai-completions'}


#: OpenRouter itself, where neither Varic's relay nor the sandbox's proxy stands in front of it.
OPENROUTER = 'https://openrouter.ai/api/v1'


def openrouter_models(model, given=''):
    """Pi's models.json for one OpenRouter turn: `model`, by OpenRouter's own id, on Chat
    Completions at the `…/v1` base `given` names (the relay, the sandbox's proxy), else
    OpenRouter's. Pi's own list puts `anthropic/*` on the Messages API, which the relay does not
    serve, and holds no id newer than its release; a model listed here is on this wire whatever
    its id. The provider stays pi's `openrouter`: its key and its OpenRouter handling go by that
    name, not by the address."""
    base = json.loads(given)['providers']['openrouter']['baseUrl'] if given else OPENROUTER
    entry = {'baseUrl': base, 'models': [{'id': model, 'api': PI_API['chat-completions']}]}
    return json.dumps({'providers': {'openrouter': entry}})


def endpoint(url, token, model, wire=''):
    """pi on the project's own server, on the wire the connection detected (chat completions
    when it says none — a connection stored before the wire was recorded)."""
    from credentials_core.urlguard import agent_url

    entry = {
        'baseUrl': agent_url(url, wire)[0],
        'api': PI_API.get(wire, PI_API['chat-completions']),
        'apiKey': '$VARIC_ENDPOINT_KEY',
    }
    entry['models'] = [{'id': model}] if model else []
    return Login(
        'pi',
        'endpoint',
        {'VARIC_ENDPOINT_KEY': token or 'none'},
        {'models.json': json.dumps({'providers': {'endpoint': entry}})},
    )
