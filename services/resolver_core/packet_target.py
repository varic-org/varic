"""`TargetPacket` -> dataclass, defensively.

A LEAF module (imports nothing from this package). Every field here is OPTIONAL as far as
this parser is concerned: the packet contract is "closed envelope, OPEN payloads"
(`services/backend/devtools/extension/ingest.py`), the extension ships through a store
review, and a resolver that raises on a field it has not met is a resolver that stops
working the week a new capture mode ships.

So: coerce, never validate. Anything unrecognised is carried on `.raw` and not interpreted.
"""

from dataclasses import dataclass, field


def as_dict(v) -> dict:
    return v if isinstance(v, dict) else {}


def as_list(v) -> list:
    return v if isinstance(v, list) else []


def as_str(v) -> str:
    return v if isinstance(v, str) else ''


def as_int(v, default: int = 0) -> int:
    return v if isinstance(v, int) and not isinstance(v, bool) else default


def str_map(v) -> dict:
    """A {str: str} view of an open map — non-string values are stringified, not dropped."""
    return {str(k): (val if isinstance(val, str) else str(val)) for k, val in as_dict(v).items()}


@dataclass
class FrameworkHint:
    """`identity.framework` — the highest-value field in the schema and the most often
    absent (React dev builds expose `_debugSource`; production builds do not). Memo §1.3
    says branch HARD on its presence, which is why it is its own object and not four
    loose fields."""

    file: str = ''
    line: int = 0
    component: str = ''
    source: str = ''
    confidence: str = ''
    raw: dict = field(default_factory=dict)


@dataclass
class MatchedRule:
    """One authored rule. `readable=False` is load-bearing: it is the difference between
    "no rule matched" and "I was not allowed to look" (cross-origin sheet), which memo
    §1.3 names as the most likely cause of a confidently-wrong diff."""

    sheet: str = ''
    readable: bool = False
    selector: str = ''
    declarations: dict = field(default_factory=dict)
    reason: str = ''
    raw: dict = field(default_factory=dict)


@dataclass
class Target:
    target_id: str = ''
    css: str = ''
    css_stable: str = ''
    xpath: str = ''
    aria_role: str = ''
    aria_name: str = ''
    tag: str = ''
    element_id: str = ''
    classes: list = field(default_factory=list)
    attributes: dict = field(default_factory=dict)
    framework: FrameworkHint | None = None
    text_own: str = ''
    text_full: str = ''
    text_normalized: str = ''
    text_truncated: bool = False
    computed: dict = field(default_factory=dict)
    matched_rules: list = field(default_factory=list)
    ancestors: list = field(default_factory=list)
    siblings: dict = field(default_factory=dict)
    crop_asset_id: str = ''
    raw: dict = field(default_factory=dict)

    @property
    def testid(self) -> str:
        """The first test-id-shaped attribute, whatever the customer calls it."""
        for key in ('data-testid', 'data-test-id', 'data-test', 'data-cy', 'data-qa'):
            value = as_str(self.attributes.get(key))
            if value:
                return value
        return ''

    @property
    def has_readable_rule(self) -> bool:
        return any(r.readable and r.declarations for r in self.matched_rules)

    def label(self) -> str:
        """A short human/model-readable handle for prompts and logs."""
        bits = [self.tag or 'element']
        if self.element_id:
            bits.append('#' + self.element_id)
        if self.classes:
            bits.append('.' + '.'.join(str(c) for c in self.classes[:3]))
        if self.testid:
            bits.append(f'[testid={self.testid}]')
        return ''.join(bits)


def parse_rule(obj) -> MatchedRule:
    raw = as_dict(obj)
    return MatchedRule(
        sheet=as_str(raw.get('sheet')),
        readable=raw.get('readable') is True,
        selector=as_str(raw.get('selector')),
        declarations=str_map(raw.get('declarations')),
        reason=as_str(raw.get('reason')),
        raw=raw,
    )


def parse_framework(obj) -> FrameworkHint | None:
    raw = as_dict(obj)
    if not raw:
        return None
    return FrameworkHint(
        file=as_str(raw.get('file')),
        line=as_int(raw.get('line')),
        component=as_str(raw.get('react_component_hint')) or as_str(raw.get('component')),
        source=as_str(raw.get('source')),
        confidence=as_str(raw.get('confidence')),
        raw=raw,
    )


def parse_target(target_id: str, obj) -> Target:
    raw = as_dict(obj)
    selectors = as_dict(raw.get('selectors'))
    aria = as_dict(selectors.get('aria'))
    identity = as_dict(raw.get('identity'))
    text = as_dict(raw.get('text'))
    return Target(
        target_id=as_str(raw.get('target_id')) or target_id,
        css=as_str(selectors.get('css')),
        css_stable=as_str(selectors.get('css_stable')),
        xpath=as_str(selectors.get('xpath')),
        aria_role=as_str(aria.get('role')),
        aria_name=as_str(aria.get('name')),
        tag=as_str(identity.get('tag')),
        element_id=as_str(identity.get('id')),
        classes=[as_str(c) for c in as_list(identity.get('classes')) if as_str(c)],
        attributes=str_map(identity.get('attributes')),
        framework=parse_framework(identity.get('framework')),
        text_own=as_str(text.get('own')),
        text_full=as_str(text.get('full')),
        text_normalized=as_str(text.get('normalized')),
        text_truncated=text.get('truncated') is True,
        computed=str_map(raw.get('computed')),
        matched_rules=[parse_rule(r) for r in as_list(raw.get('matched_rules'))],
        ancestors=[as_dict(a) for a in as_list(raw.get('ancestors'))],
        siblings=as_dict(raw.get('siblings')),
        crop_asset_id=as_str(raw.get('crop_asset_id')),
        raw=raw,
    )
