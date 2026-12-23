"""resolver_core — a mark-up packet from a live page, read into dataclasses.

A plain Python LIBRARY: no Django, no FastAPI, no HTTP client, no service.

Modules:
  packet.py          — the packet envelope -> dataclasses, defensively (open payloads)
  packet_target.py   — the TargetPacket half of the same, leaf
  fixture_packets.py — packets the tests share

Run: PYTHONPATH=services python -m unittest discover -s services/resolver_core -t services
"""

from .packet import Entry, Packet, parse_packet

__all__ = ['Entry', 'Packet', 'parse_packet']
