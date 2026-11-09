import json
import logging

from django.db import models

from core.models import TimestampedModel
from credentials_core import urlguard

from ..crypto import decrypt, encrypt

log = logging.getLogger(__name__)


class ModelSecrets(TimestampedModel):
    """The model sign-ins a project or a workspace holds, encrypted at rest. Abstract: the
    project's row (`ProjectCredential`) and the workspace's (`WorkspaceCredential`) store the
    same three blobs (keys, ChatGPT sign-in, model server), and `credresolve.model_keys` reads the project's first, then the
    workspace's.

    Anthropic is NOT in `provider_keys_enc` and never will be: it is an identity, so it lives
    on an `agentbuilder.Connection` like GitHub does (a row with `project` NULL is the
    workspace's)."""

    # Per-provider API keys BEYOND Anthropic, as an encrypted JSON {provider: key}.
    provider_keys_enc = models.BinaryField(null=True, blank=True)

    # A ChatGPT sign-in for agents: the codex CLI's `auth.json` text, encrypted (`agents_chatgpt`).
    chatgpt_auth_enc = models.BinaryField(null=True, blank=True)

    # A model server the user runs (vLLM, llama.cpp, Ollama, LM Studio, LiteLLM), as an
    # encrypted JSON {base_url, auth_token, models} — the same shape as the two blobs above.
    #
    # ONE blob rather than a plain URL column beside an encrypted key, because the address is
    # not reliably the non-secret half: `https://user:tok@box/v1` is a legal thing to paste
    # into an address field, and a column nothing treats as secret would then hold one. It
    # cannot ride `provider_keys` either — that setter `str()`-coerces its values, so a pair
    # stringifies into junk the moment it is saved.
    endpoint_enc = models.BinaryField(null=True, blank=True)

    class Meta:
        abstract = True

    @property
    def chatgpt_auth(self) -> str:
        if not self.chatgpt_auth_enc:
            return ''
        try:
            return decrypt(self.chatgpt_auth_enc)
        except Exception:  # noqa: BLE001 -- a blob that outlived its key reads as signed out
            return ''

    @chatgpt_auth.setter
    def chatgpt_auth(self, value):
        self.chatgpt_auth_enc = encrypt(value) if value else None

    @property
    def extra_provider_keys(self) -> dict:
        """The non-Anthropic provider keys, decrypted on access. {} when unset.
        Degrades to {} on a corrupt/undecryptable blob rather than 500-ing the
        credentials endpoint — fails CLOSED, same posture as app_env."""
        if not self.provider_keys_enc:
            return {}
        try:
            return json.loads(decrypt(bytes(self.provider_keys_enc)))
        except Exception:
            log.warning('provider keys of %s are undecryptable/corrupt — degrading to none', self)
            return {}

    @extra_provider_keys.setter
    def extra_provider_keys(self, value):
        clean = {str(k): str(v).strip() for k, v in dict(value or {}).items() if str(v).strip()}
        self.provider_keys_enc = encrypt(json.dumps(clean)) if clean else None

    @property
    def endpoint(self) -> dict:
        """The model server this project connected — {base_url, auth_token, models} — or {}.

        Degrades to {} on a corrupt/undecryptable blob rather than raising, the same
        fail-CLOSED posture `app_env` and `extra_provider_keys` take, and for the sharper
        R127 reason: this row sits on the claim gate's path, so a raise here 500s every
        claim instead of reading as "no server connected".
        """
        if not self.endpoint_enc:
            return {}
        try:
            return json.loads(decrypt(self.endpoint_enc))
        except Exception:
            log.warning(
                'the server connection of %s is undecryptable/corrupt — degrading to no server',
                self,
            )
            return {}

    @endpoint.setter
    def endpoint(self, value):
        """Normalised through `urlguard.canonical`, which is the ONE rule — the probe, the
        wire and this store all call it, and `test_urlguard.OneNormaliserOrNone` fails if a
        second grows back. This setter WAS that second rule (`.strip().rstrip('/')`), which
        is how an address carrying a fragment tested green and then dialled the server root.

        AN EMPTY ADDRESS CLEARS THE WHOLE CONNECTION. There is no such thing as a key for
        nowhere or a model list from nobody, so the values live and die together — which is
        what makes disconnect one assignment rather than several that can half-fail.

        `tool_support` is the same discipline said about the SERVER rather than a model:
        'tools' / 'no-tools' / 'unknown', and only 'no-tools' is ever acted on. An absent
        key — an older blob, or a probe that ran out of budget — is 'we could not ask',
        which refuses nothing.

        `embedding_models` is POSITIVE EVIDENCE, never a tri-state: an id is in it because a
        server said that model only embeds. So an absent key — an older blob, a server that
        answered neither capability route — reads as "nothing known", i.e. everything
        selectable, which is the one default that cannot wrongly disable a working model.
        """
        data = dict(value or {})
        base_url = urlguard.canonical(data.get('base_url'))
        if not base_url:
            self.endpoint_enc = None
            return
        self.endpoint_enc = encrypt(
            json.dumps(
                {
                    'base_url': base_url,
                    'auth_token': str(data.get('auth_token') or '').strip(),
                    'models': [str(m) for m in (data.get('models') or [])],
                    'embedding_models': [str(m) for m in (data.get('embedding_models') or [])],
                    'tool_support': str(data.get('tool_support') or ''),
                    # THE WHITELIST ABOVE IS SILENT (D18): a key assigned into this blob and
                    # not named here never reaches disk, with no error. `compat` is the
                    # per-model compatibility record (`credentials_core.compat`); a dict or
                    # nothing, never a shape this setter invents.
                    'compat': dict(data['compat']) if isinstance(data.get('compat'), dict) else {},
                    # Test server's summary of the run this connection was saved on
                    # (`credentials_core.checks.summary`): statuses only, never evidence.
                    # Additive — an older build drops it on its next save (D20).
                    'checks': dict(data['checks']) if isinstance(data.get('checks'), dict) else {},
                }
            )
        )
