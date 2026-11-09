import json

from django.db import models

from ...crypto import decrypt, encrypt
from ..model_secrets import ModelSecrets


class ProjectCredential(ModelSecrets):
    """Per-project, user-entered settings that are not an IDENTITY, encrypted at rest.

    It used to hold the project's GitHub token and Anthropic key. It does not any more:
    those are identities, they live on an `agentbuilder.Connection` (the credential
    consolidation, `docs/private/GITHUB_IDENTITY_PLAN.md` Phase 2), and this row keeping a second
    copy is exactly the two-store read the consolidation deleted. What is left are the two
    blobs that were never identities: the env the booting app receives, and the
    non-Anthropic vendor keys. The validation stamps went the same way as the secrets —
    onto the connection that acts — because a gate reading "is set" off one record and "was
    validated" off another is the two-store defect wearing a different hat.

    Secrets are Fernet-encrypted (see devtools.crypto) — NEVER plaintext (do not copy the
    RunnerToken pattern). ``github_repo`` is intentionally NOT duplicated here;
    Project.github_repo is the single source of truth.
    """

    project = models.OneToOneField('Project', on_delete=models.CASCADE, related_name='credential')

    # User-supplied env vars (DB URLs, API keys, flags) injected into the user's app
    # when we boot it (cage + preview). Secret-bearing → encrypted, write-only, never
    # echoed. Stored as an encrypted JSON dict, mirroring the token fields above.
    app_env_enc = models.BinaryField(null=True, blank=True)

    # AI providers → Check now: each API key's last vendor check, {vendor: {ok, at, error}}.
    # Non-secret — the answer is a status code and a fixed sentence, never the key.
    provider_checks = models.JSONField(default=dict, blank=True)

    def __str__(self):
        return f'Credentials for {self.project.name}'

    # --- decrypt-on-access: never cache plaintext on the instance ---

    @property
    def app_env(self) -> dict:
        """Decrypt the stored env dict on access. {} when unset. Never cached on
        the instance (plaintext must not survive past the read). A blob that outlived
        its key (InvalidToken) or got corrupted degrades to {} + a warning rather than
        500-ing the status endpoint and crashing every preview boot — fails CLOSED."""
        if not self.app_env_enc:
            return {}
        try:
            return json.loads(decrypt(self.app_env_enc))
        except Exception:
            import logging

            logging.getLogger(__name__).warning(
                'app_env for project %s is undecryptable/corrupt — degrading to no app-env',
                self.project_id,
            )
            return {}

    @app_env.setter
    def app_env(self, value):
        self.app_env_enc = encrypt(json.dumps(dict(value))) if value else None
