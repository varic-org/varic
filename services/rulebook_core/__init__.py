"""Rulebook policy shared by all three planes.

`responsive_profile` — the responsive idiom-conformance profile: an LLM auditor detects a
repo's styling stack, responsive mechanism and breakpoints; a static, code-owned map here
converts the detected STACK into a `responsive_method`. The model never emits the method,
because the gate and the build depend on it being deterministic.

It lived in `preview_core` for a Phase-E dedup (docs/private/CLICKABLE_TWIN_PLAN.md §E) and
moved out when preview was removed: its consumers were never preview. The runner's idiom
gate hard-blocks every ticket on it (`runner/gates.py`), and the cloud rulebook export
renders it into the rulebook the runner reads (`devtools/rulebook.py`).

Pure: no I/O, no Django, no framework. That is what lets all three planes share it, and
what lets the runner keep a byte-copy (it deploys standalone and cannot import this
package there) pinned by `devtools/test_responsive_profile_mirror.py`.
"""
