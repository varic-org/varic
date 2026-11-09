"""The paths the UI names and the backend deliberately does NOT serve, and why each one is.

EVERY ENTRY IS A PRODUCT DECISION, NOT A SUPPRESSION. The reason string is shown by the gate,
so it has to survive being read by whoever hits the 404 in a year. A row is only honest while
the UI is gated to match: if a declared path is still reachable on screen, this file has
turned a CI failure into a customer-facing 404 — the exact thing the gate exists to prevent.
Say which gate holds each row, by name.

A ratchet: the gate fails on an entry the UI no longer calls, so this may only shrink.
"""

DECLARED_UNSERVED: dict = {}
