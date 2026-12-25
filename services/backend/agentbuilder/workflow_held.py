"""What a workflow save leaves alone: a step that uses a connection limited to chosen people,
when the person saving is not one of them. That step is stored as it was -- its type and every
setting -- and only its name and its place on the canvas are theirs; removing it is. They cannot
put such a connection on a step that did not have it."""

from ninja.errors import HttpError

from credentials_core.sources import selected_ids
from devtools.connection_scope import closed

CONNECTION = 'connection'
ADDED = "'{label}' can't use {name}: it is limited to chosen people and you are not one of them."


def _config(node) -> dict:
    config = node.get('config')
    return config if isinstance(config, dict) else {}


def _named(node) -> set:
    """The connection ids a step names: its ticked sources and the one it reads or writes."""
    cfg = _config(node).get('cfg')
    cfg = cfg if isinstance(cfg, dict) else {}
    return (selected_ids(cfg) or set()) | {str(cfg.get(CONNECTION) or '').strip()}


def _stored(old, sent) -> dict:
    """`old` as it is stored, with the name and the position `sent` gives it."""
    config = dict(_config(old))
    if 'label' in _config(sent):
        config['label'] = _config(sent)['label']
    return {**old, 'config': config, 'position': sent.get('position')}


def hold(saver, project, before, nodes) -> None:
    """Rewrites `nodes` (the save) in place against `before` (the stored steps); 400 for a
    connection `saver` may not use on a step that did not have it."""
    shut = {str(pk): name for pk, name in closed(saver, project).items()}
    if not shut:
        return
    was = {n.get('id'): n for n in before or []}
    for i, node in enumerate(nodes):
        old = was.get(node.get('id'))
        if old is not None and _named(old) & shut.keys():
            nodes[i] = _stored(old, node)
        elif new := sorted(_named(node) & shut.keys()):
            label = str(_config(node).get('label') or '').strip() or node.get('id')
            raise HttpError(400, ADDED.format(label=label, name=shut[new[0]]))
