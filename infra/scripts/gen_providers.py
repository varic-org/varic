#!/usr/bin/env python3
"""Write the app's copy of the provider registry from its one source,
services/backend/devtools/providers.py (REGISTRY), the way gen_model_catalog.py writes the model
catalog: a checked-in module, no runtime file loading, and `--check` fails on drift.

Usage:
    python3 infra/scripts/gen_providers.py           # rewrite apps/frontend/src/providers/registry_gen.ts
    python3 infra/scripts/gen_providers.py --check   # exit 1 on drift (tests)
"""

import importlib.util
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SOURCE = os.path.join(ROOT, 'services', 'backend', 'devtools', 'providers.py')
TARGET = os.path.join(ROOT, 'apps', 'frontend', 'src', 'providers', 'registry_gen.ts')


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


def main() -> int:
    check = '--check' in sys.argv[1:]
    body = render()
    current = open(TARGET).read() if os.path.exists(TARGET) else None
    if current == body:
        if check:
            print('providers: the app copy matches the registry')
        return 0
    if check:
        print('provider registry drift — regenerate with python3 infra/scripts/gen_providers.py',
              file=sys.stderr)  # fmt: skip
        return 1
    with open(TARGET, 'w') as f:
        f.write(body)
    print(f'wrote {os.path.relpath(TARGET, ROOT)}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
