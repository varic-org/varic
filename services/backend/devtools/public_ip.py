"""The app server's public IP when its config names none (R797 item 9): ask the internet once.

`VARIC_PUBLIC_IP` wins whenever it is set. Without it, Settings › About asks a "what's my IP"
service on its first read and keeps the answer for the life of the process. A failure is kept
for `RETRY_AFTER` seconds, so a server with no internet route does not wait on every page load.
An answer that is not a public IPv4 address counts as a failure: a private one is never shown.
"""

import ipaddress
import threading
import time

import requests
from django.conf import settings

from credentials_core import private_reach

#: The same two services infra/scripts/selfhost/trial.sh asks, in the same order.
SERVICES = ('https://api.ipify.org', 'https://ifconfig.me/ip')
TIMEOUT = 3
RETRY_AFTER = 600

_lock = threading.Lock()
_cached = {'ip': None, 'failed_at': None}


def _ask():
    for url in SERVICES:
        try:
            resp = requests.get(url, timeout=TIMEOUT, headers={'User-Agent': 'varic'})
            text = resp.text.strip() if resp.ok else ''
            if ipaddress.ip_address(text).version == 4:
                return private_reach.public_ip(text)
        except (requests.RequestException, ValueError):  # BadEntry is a ValueError too
            continue
    return None


def detected():
    """This process's detected public IP, or None. Asks at most once per `RETRY_AFTER`."""
    with _lock:
        if _cached['ip']:
            return _cached['ip']
        failed = _cached['failed_at']
        if failed is not None and time.monotonic() - failed < RETRY_AFTER:
            return None
        ip = _ask()
        _cached.update(ip=ip, failed_at=None if ip else time.monotonic())
        return ip


def app_server():
    """`(ip, source)`: the configured IP and 'config', else a detected one and 'detected'."""
    if settings.VARIC_PUBLIC_IP:
        return settings.VARIC_PUBLIC_IP, 'config'
    ip = detected()
    return (ip, 'detected') if ip else (None, None)


def forget():
    """Tests: drop what was learned."""
    with _lock:
        _cached.update(ip=None, failed_at=None)
