"""Renders a scan's rule rows as the system-layer Markdown (sections as H2, keys as H3).

Re-exported from `tasks`.
"""


def scan_rulebook(rules):
    """Build Markdown string from scan rules.

    Input: list of dicts with keys (section, key, body, evidence).
    Output: Markdown string with sections as H2 headings, keys as H3 sub-headings.
    """
    if not rules:
        return ''

    by_section = {}
    for rule in rules:
        section = rule.get('section', '').strip()
        if section:
            by_section.setdefault(section, []).append(rule)

    if not by_section:
        return ''

    parts = []
    for section in sorted(by_section):
        parts.append(f'\n## {section}\n')
        for rule in sorted(by_section[section], key=lambda r: r.get('key', '')):
            key = rule.get('key', '').strip()
            body = rule.get('body', '').strip()
            if key and body:
                parts.append(f'\n### {key}\n\n{body}\n')

    return ''.join(parts)
