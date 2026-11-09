#!/usr/bin/env python
"""Django management entrypoint stand-in (§8 basket: non-JS frontend).

This repo has NO package.json, so detect_dev_cmd() returns None and the cage classifies it
`no_dev_server` — an honest, actionable outcome (there is no JS dev server to boot for a
preview). This is the one basket entry that reaches its reason_code with zero install and
zero boot, which makes it the safe dev-laptop mechanics smoke for the harness.
"""
import sys

if __name__ == "__main__":
    sys.stderr.write(
        "non-js-frontend: this is a Django app; there is no JS dev server to preview.\n"
    )
    sys.exit(0)
