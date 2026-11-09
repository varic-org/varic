from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import close_old_connections
from django.utils import timezone

from .credresolve import chatgpt_auth_for, chatgpt_holder
from .models import ChatGptLogin, ProjectCredential, WorkspaceCredential

#: The codex CLI's own OAuth client: a renewed sign-in is the one the CLI made.
CLIENT_ID = 'app_EMoamEEZ73f0CkXaXp7hrann'
TOKEN_URL = 'https://auth.openai.com/oauth/token'
RENEW_S = 2 * 24 * 3600
#: codex renews a sign-in itself once its last renewal is 8 days old, inside a throwaway home a
#: ticket or setup run cannot hand back. Renewed here first, a run never needs to.
STALE_S = 7 * 24 * 3600
HOSTED_REFUSAL = (
    'ChatGPT sign-in is kept on your own computer: add it in the Varic desktop app '
    'under "Just me, on this computer".'
)
TTL_S = 15 * 60
_ANSI = re.compile(r'\x1b\[[0-9;]*m')
_URL = re.compile(r'https://auth\.openai\.com/\S+')
_CODE = re.compile(r'\b[A-Z0-9]{4}-[A-Z0-9]{4,5}\b')


def _claims(auth: dict, token: str) -> dict:
    try:
        body = auth['tokens'][token].split('.')[1]
        return json.loads(base64.urlsafe_b64decode(body + '=' * (-len(body) % 4)))
    except (KeyError, IndexError, TypeError, ValueError, AttributeError):
        return {}


def account(text: str) -> str:
    """The signed-in ChatGPT account's email, '' when unreadable."""
    try:
        return str(_claims(json.loads(text), 'id_token').get('email') or '')
    except ValueError:
        return ''


def _row(project, workspace, create=False):
    """The row this scope stores a sign-in on: the project's override, else the workspace's."""
    if project is None:
        return WorkspaceCredential.of(workspace, create)
    if create:
        return ProjectCredential.objects.get_or_create(project=project)[0]
    return ProjectCredential.objects.filter(project=project).first()


def _write(row, text: str) -> None:
    row.chatgpt_auth = text
    row.save(update_fields=['chatgpt_auth_enc', 'updated_at'])


def save(project, text: str, workspace=None, row=None) -> None:
    """Store a sign-in on the project (its override) or, `project` None, on the workspace --
    on `row` when given: the one the sign-in was started for."""
    from .credresolve import use_own_keys

    _write(row or _row(project, workspace, create=True), text)
    if project is not None:
        use_own_keys(project)


def stored(project=None, workspace=None) -> str:
    """The sign-in that acts: the project's own, else its workspace's (`credresolve`)."""
    return chatgpt_auth_for(project, workspace=workspace)


def renewed(project, text: str, workspace=None) -> None:
    """Put a renewed sign-in back on the row it came from; nothing when none acts."""
    if (row := chatgpt_holder(project, workspace=workspace)) is not None:
        _write(row, text)


def spends(project) -> bool:
    """Whether tickets and setup of `project` spend its ChatGPT sign-in on OpenAI models, in
    place of its OpenAI key: it holds one and runs on this computer. A box never holds a raw
    credential (R435), so there the OpenAI key is the only one."""
    from . import api, local_box

    return local_box.runs_here(project) and not api._on_llm_proxy(project) and bool(stored(project))


def _renewed_at(auth: dict) -> float:
    try:
        return datetime.fromisoformat(str(auth['last_refresh']).replace('Z', '+00:00')).timestamp()
    except (KeyError, ValueError):
        return time.time()


def start(project=None, workspace=None) -> dict:
    """Begin a device-code sign-in: {login_id, url, code}. The CLI waits for the person and
    stores the sign-in on the project (`project` None: the workspace) when they approve."""
    if not settings.PERSONAL_LOGINS_STORE:
        raise ValueError(HOSTED_REFUSAL)
    from agents_core import harnesses  # not at import: it loads the codex harness

    workspace = workspace if workspace is not None else project.workspace
    home = tempfile.mkdtemp(prefix='varic-chatgpt-')
    try:
        argv = harnesses.command('codex')
        proc = subprocess.Popen([*argv, 'login', '--device-auth'], cwd=home, text=True,
                                env={**os.environ, 'CODEX_HOME': home, 'NO_COLOR': '1'},
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, creationflags=harnesses.FLAGS)  # fmt: skip
    except (OSError, harnesses.Unavailable) as exc:
        shutil.rmtree(home, ignore_errors=True)
        raise ValueError(f'ChatGPT sign-in needs the codex CLI here: {exc}') from None
    login = ChatGptLogin.objects.create(workspace=workspace, project=project)
    # The row is picked now: a switch of hosted workspace before approval must not move it.
    holder = _row(project, workspace, create=True)
    seen, ready = {}, threading.Event()

    def watch():
        try:
            for line in proc.stdout:
                line = _ANSI.sub('', line)
                if 'url' not in seen and (m := _URL.search(line)):
                    seen['url'] = m.group(0)
                elif 'url' in seen and 'code' not in seen and (m := _CODE.search(line)):
                    seen['code'] = m.group(0)
                    ready.set()
            proc.wait()
            auth = Path(home, 'auth.json')
            if proc.returncode == 0 and auth.is_file():
                text = auth.read_text()
                save(project, text, workspace, holder)
                ChatGptLogin.objects.filter(pk=login.pk).update(state='done', account=account(text))
            else:
                ChatGptLogin.objects.filter(pk=login.pk).update(state='failed')
        finally:
            ready.set()
            shutil.rmtree(home, ignore_errors=True)
            close_old_connections()

    threading.Thread(target=watch, name='varic-chatgpt-login', daemon=True).start()
    ready.wait(30)
    if 'code' not in seen:
        proc.kill()
        raise ValueError('ChatGPT did not give a sign-in code. Try again in a minute.')
    return {'login_id': str(login.pk), **seen}


def status(project, login_id: str, workspace=None) -> dict:
    """{state: pending | done | failed | expired, account?, error?}."""
    scope = (
        {'project': project}
        if project is not None
        else {'project__isnull': True, 'workspace': workspace}
    )
    try:
        login = ChatGptLogin.objects.filter(pk=login_id, **scope).first()
    except (ValueError, ValidationError):
        login = None
    age = (timezone.now() - login.created_at).total_seconds() if login else 0
    if login is None or (login.state == 'pending' and age > TTL_S):
        return {'state': 'expired'}
    if login.state == 'failed':  # the CLI gives up when its code runs out, unapproved
        why = (
            'The code expired before it was approved.'
            if age > TTL_S - 60
            else 'The sign-in did not finish.'
        )
        return {'state': 'failed', 'error': f'{why} Get a new code.'}
    return {'state': login.state, **({'account': login.account} if login.state == 'done' else {})}


def sign_out(project=None, workspace=None) -> None:
    """Clear this scope's own sign-in: the project's override, or the workspace's."""
    cred = _row(project, workspace)
    if cred and cred.chatgpt_auth_enc:
        _write(cred, '')


def fresh(project=None, workspace=None) -> str:
    """The acting sign-in, renewed first when its access token is close to expiring or codex would renew it itself during a run (`STALE_S`). '' when
    none acts. A refused renewal keeps the old one: the turn then says what failed."""
    text = stored(project, workspace)
    if not text:
        return ''
    auth = json.loads(text)
    expiring = _claims(auth, 'access_token').get('exp', 0) - time.time() < RENEW_S
    if not expiring and time.time() - _renewed_at(auth) < STALE_S:
        return text
    try:
        resp = httpx.post(TOKEN_URL, timeout=20, json={
            'client_id': CLIENT_ID, 'grant_type': 'refresh_token', 'scope': 'openid profile email',
            'refresh_token': auth['tokens']['refresh_token']})  # fmt: skip
        resp.raise_for_status()
        new = resp.json()
    except (httpx.HTTPError, KeyError, ValueError):
        return text
    tokens = {
        **auth['tokens'],
        **{k: new[k] for k in ('id_token', 'access_token', 'refresh_token') if new.get(k)},
    }
    text = json.dumps({**auth, 'tokens': tokens, 'last_refresh': datetime.now(UTC).isoformat()})
    renewed(project, text, workspace)
    return text
