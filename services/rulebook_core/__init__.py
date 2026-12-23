"""Rulebook policy shared by every plane.

`responsive_profile` — the responsive idiom-conformance profile: an LLM auditor detects a
repo's styling stack, responsive mechanism and breakpoints; a static, code-owned map here
converts the detected STACK into a `responsive_method`. The model never emits the method,
because the gate and the build depend on it being deterministic.

The cloud rulebook export renders it into the rulebook an agent reads
(`devtools/rulebook.py`).

Pure: no I/O, no Django, no framework. That is what lets every plane share it.
"""
