from __future__ import annotations

from agents_core import routing
from agents_core.models import FASTISH

from . import agents_login, decide, execution, providers


def fast(ctx, provider: str, agent_model: str = '') -> str:
    """The quickest model on this provider: the catalog's fast pick, else a fast-sounding live
    model, else the agent's own. On a provider whose models are looked up live (a gateway) it
    is the agent's own: the key is never spent on a model its owner did not choose."""
    if providers.BY_ID.get(provider, {}).get('live_models'):
        return agent_model
    listing = agents_login.list_models(ctx, provider)
    free = agent_model.endswith(':free')
    # Never a model on the project's own server that has not passed Test server (D2, G3).
    blocked = {m['id'] for m in listing['models'] if 'untested' in (m.get('capabilities') or ())}
    picks = [r['id'] for r in listing['curated'] if r.get('fast') and r['id'] not in blocked]
    picks = [m for m in picks if m.endswith(':free')] or picks if free else picks
    if picks:
        return picks[0]
    live = [
        m['id'] for m in listing['models'] if m['id'] not in blocked and FASTISH.search(m['id'])
    ]
    live = [m for m in live if m.endswith(':free')] or live if free else live
    return live[0] if live else agent_model


def _target(login: dict):
    if login['provider'] == 'endpoint':
        return 'endpoint', login['endpoint'].get('token') or 'none', login['endpoint']['base_url']
    return login['provider'], login['key'], None


VIA = {decide.JEV: 'openrouter-decisions', decide.LUNA: 'openai-decisions', 'llm': 'chat-model'}


def classify(agent, config: dict, message: str, context=()) -> dict:
    """{'route', 'agent_id', 'confidence', 'model', 'answer', 'via'} for one message."""
    from llm_core.providers import vendor_complete

    routes = config.get('routes') or []
    message = routing.with_context(message, context)
    ctx = execution.of_agent(agent)
    kind, _, decision_model = decide.which(ctx.project, ctx.workspace)
    if kind and not config.get('model'):
        return _decided(ctx, routes, message, VIA[kind], decision_model)
    login = agents_login.for_box(
        ctx, agent.provider, model=config.get('model') or agent.model or ''
    )
    owner = f'Project "{ctx.project.name}"' if ctx.project else f'Agent "{agent.name}"'
    if login is None or not login.get('key') and login['provider'] != 'endpoint':
        raise ValueError(f'{owner} has no key for its router: add an OpenRouter or '
                         'OpenAI key in Settings → AI providers, for the decision model.')  # fmt: skip
    model = config.get('model') or fast(ctx, login['provider'], agent.model)
    if not model:  # a gateway agent with no model: nothing its owner chose to ask
        raise ValueError(f'{owner} has no model for its router: pick the router’s model, '
                         'or give the agent one.')  # fmt: skip
    if login['provider'] == 'endpoint':  # the server that serves the model it settled on
        login = agents_login.for_box(ctx, agent.provider, model=model) or login
    if refusal := agents_login.untested(ctx, login['provider'], model):
        raise ValueError(refusal)
    vendor, key, base_url = _target(login)
    prompt = routing.prompt_for(routes, message)
    answer = ''
    for _ in range(2):
        try:
            answer = vendor_complete.complete(vendor, model, key, prompt, max_tokens=1024, timeout=60,
                                              base_url=base_url).text  # fmt: skip
        except Exception as exc:
            answer = f'(error) {exc}'[:300]
            continue
        if answer:
            break
    return {
        **routing.pick(routes, answer, model),
        'via': 'router-model' if config.get('model') else 'fallback',
    }


def _decided(ctx, routes, message, via, model) -> dict:
    names = [f'{i + 1}. {r["name"]}' for i, r in enumerate(routes)]
    pick, confidence = decide.choice(
        ctx.project, 'Which agent should handle this message? Pick none when no agent clearly fits.',
        {n: r.get('description', '') for n, r in zip(names, routes, strict=True)}, message,
        workspace=ctx.workspace,
    )  # fmt: skip
    index = names.index(pick) if pick and confidence >= routing.FLOOR else None
    return {'route': index, 'agent_id': routes[index]['agent_id'] if index is not None else None,
            'confidence': confidence, 'model': model, 'answer': pick or 'none', 'via': via}  # fmt: skip
