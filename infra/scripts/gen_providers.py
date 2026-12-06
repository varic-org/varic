#!/usr/bin/env python3
"""Write the app's copy of the provider registry from its one source,
services/backend/devtools/providers.py (REGISTRY), the way gen_model_catalog.py writes the model
catalog: a checked-in module, no runtime file loading, and `--check` fails on drift.

It also writes the app's copy of the prefixes a stored model id may open with, from
services/model_catalog.json: the vendors of its rows and its reserved `namespaces`, the two
sets `typed()` reads in the Python copies (model_catalog_gen.py).

Usage:
    python3 infra/scripts/gen_providers.py           # rewrite apps/frontend/src/providers/*_gen.ts
    python3 infra/scripts/gen_providers.py --check   # exit 1 on drift (tests)
"""

import importlib.util
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SOURCE = os.path.join(ROOT, 'services', 'backend', 'devtools', 'providers.py')
TARGET = os.path.join(ROOT, 'apps', 'frontend', 'src', 'providers', 'registry_gen.ts')
CATALOG = os.path.join(ROOT, 'services', 'model_catalog.json')
IDS_TARGET = os.path.join(ROOT, 'apps', 'frontend', 'src', 'providers', 'modelIds_gen.ts')


def _registry():
    spec = importlib.util.spec_from_file_location('providers_source', SOURCE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.REGISTRY


def render() -> str:
    registry = _registry()
    ids = ' | '.join(f"'{p['id']}'" for p in registry)
    body = json.dumps(list(registry), indent=2, ensure_ascii=False)
    return (
        '// GENERATED — DO NOT EDIT. Source of truth: services/backend/devtools/providers.py.\n'
        '// Regenerate: python3 infra/scripts/gen_providers.py (drift fails its --check).\n'
        "import type { ProviderDef } from './types'\n\n"
        f'export type ProviderId = {ids}\n\n'
        f'export const REGISTRY: ProviderDef[] = {body}\n'
    )


def render_ids() -> str:
    with open(CATALOG) as f:
        data = json.load(f)
    vendors = list(dict.fromkeys(m['provider'] for m in data['models']))
    namespaces = [n['provider'] for n in data['namespaces']]
    return (
        '// GENERATED — DO NOT EDIT. Source of truth: services/model_catalog.json.\n'
        '// Regenerate: python3 infra/scripts/gen_providers.py (drift fails its --check).\n'
        '// The prefixes a stored model id may open with, as `typed()` reads them in the\n'
        '// Python copies of the catalog (model_catalog_gen.py).\n\n'
        "/** The vendors a typed id names: `<vendor>/<the vendor's own id>`. */\n"
        f'export const TYPED_VENDORS: readonly string[] = {json.dumps(vendors)}\n\n'
        '/** A gateway’s reserved namespace: `<namespace>/<vendor>/<model>`, its own id after it. */\n'
        f'export const ID_NAMESPACES: readonly string[] = {json.dumps(namespaces)}\n\n'
        '/** What follows a namespace’s prefix: `<vendor>/<model>`, visible ASCII only. */\n'
        f'export const NAMESPACE_ID = /^(?:{data["namespace_id"].replace("/", chr(92) + "/")})$/\n'
    )


def main() -> int:
    check = '--check' in sys.argv[1:]
    drift = False
    for target, body in ((TARGET, render()), (IDS_TARGET, render_ids())):
        current = open(target).read() if os.path.exists(target) else None
        if current == body:
            continue
        drift = True
        if not check:
            with open(target, 'w') as f:
                f.write(body)
            print(f'wrote {os.path.relpath(target, ROOT)}')
    if check and drift:
        print('provider registry drift — regenerate with python3 infra/scripts/gen_providers.py',
              file=sys.stderr)  # fmt: skip
        return 1
    if check:
        print('providers: the app copy matches the registry')
    return 0


if __name__ == '__main__':
    sys.exit(main())
