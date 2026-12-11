"""Password rules Django doesn't ship. Wired in AUTH_PASSWORD_VALIDATORS, so signup,
change-password and bootstrap_admin all apply them."""

from django.core.exceptions import ValidationError


class NotBlankPasswordValidator:
    """Reject a password made only of whitespace: ten spaces pass every stock validator."""

    def validate(self, password, user=None):
        if not password.strip():
            raise ValidationError('Your password can’t be only spaces.', code='password_blank')

    def get_help_text(self):
        return 'Your password can’t be only spaces.'
