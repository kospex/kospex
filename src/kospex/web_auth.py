"""Settings for kweb's single-user authentication.

KOSPEX_WEB_PASSPHRASE and KOSPEX_API_TOKEN come from the environment, then from
$KOSPEX_HOME/kospex.auth.env. Values from that file are never put into the
environment, and no configured secret is printed, logged or named in an error.

Design: changes/202612-kweb-single-user-auth.md
"""
import os
import secrets
import stat
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping, MutableMapping, Optional

from kospex.habitat_config import AUTH_FILE_NAME, read_env_file

PASSPHRASE_VAR = "KOSPEX_WEB_PASSPHRASE"
API_TOKEN_VAR = "KOSPEX_API_TOKEN"
MIN_PASSPHRASE_LENGTH = 8
MIN_API_TOKEN_LENGTH = 32

# Carries a generated passphrase from a server's parent process to its reload
# child. Private: the child removes it as it reads it.
HANDOVER_VAR = "_KOSPEX_WEB_GENERATED_PASSPHRASE"

DEFAULT_AUTH_ENV = """\
# kospex authentication settings. Keep this file private (chmod 600).
# Values are plain text: do not reuse a password from somewhere else.
#
# Passphrase for the kweb login, at least 8 characters.
# If unset, kweb prints a new one each time it starts.
# KOSPEX_WEB_PASSPHRASE=
#
# Bearer token for kweb /api/ requests, at least 32 characters. Generate one with:
#   python3 -c "import secrets; print(secrets.token_urlsafe(32))"
# KOSPEX_API_TOKEN=
"""


class AuthConfigError(Exception):
    """The authentication settings cannot be used, so the server must not start."""


@dataclass(frozen=True)
class AuthSettings:
    # repr=False keeps the secrets out of tracebacks and debug output.
    passphrase: Optional[str] = field(repr=False)
    api_token: Optional[str] = field(repr=False)


def ensure_auth_file(path: Path) -> bool:
    """Create the commented auth file, mode 600, if there is none.

    An existing file is left as it is, content and permissions. Returns True if
    this call created it. Any other OSError is the caller's to handle.
    """
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return False
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(DEFAULT_AUTH_ENV)
    return True


def _read_auth_file(path: Path) -> dict:
    """The auth file's values, or {} when there is no file.

    Raises:
        AuthConfigError: the file is not a regular file, group or others have
            access to it, or it cannot be read.
    """
    try:
        try:
            info = os.stat(path)
        except FileNotFoundError:
            return {}
        # python-dotenv reads anything that is not a file as empty.
        if not stat.S_ISREG(info.st_mode):
            raise AuthConfigError(f"{path} is not a regular file")
        if os.name != "nt" and stat.S_IMODE(info.st_mode) & 0o077:
            raise AuthConfigError(
                f"{path} is accessible to other users. Run: chmod 600 {path}")
        return read_env_file(path)
    except OSError as error:
        raise AuthConfigError(f"Cannot read {path}: {error.strerror}") from None
    except UnicodeDecodeError:
        # Not chained: the exception holds the file's bytes.
        raise AuthConfigError(f"Cannot read {path}: it is not UTF-8 text") from None


def load_auth_settings(path: Path, environ: Mapping) -> AuthSettings:
    """The configured settings: environment, then the auth file.

    Values are stripped and an empty one counts as unset.

    Raises:
        AuthConfigError: the file is unusable, or a value is too short.
    """
    file_values = _read_auth_file(path)

    def value_of(name: str, minimum: int) -> Optional[str]:
        value = (environ.get(name) or "").strip()
        if not value:
            value = (file_values.get(name) or "").strip()
        if not value:
            return None
        if len(value) < minimum:
            raise AuthConfigError(
                f"{name} must be at least {minimum} characters "
                f"(set in the environment or {path})")
        return value

    return AuthSettings(
        passphrase=value_of(PASSPHRASE_VAR, MIN_PASSPHRASE_LENGTH),
        api_token=value_of(API_TOKEN_VAR, MIN_API_TOKEN_LENGTH),
    )


def _generate_passphrase(path: Path) -> str:
    """A new passphrase, shown on the console only: never through a logger."""
    passphrase = secrets.token_urlsafe(16)
    print("No passphrase configured. For this run only:\n"
          f"    {passphrase}\n"
          f"To set your own, edit {path}", flush=True)
    return passphrase


def resolve_settings(path: Path, environ: MutableMapping) -> AuthSettings:
    """The settings the running app uses: the passphrase is never None.

    A configured passphrase wins, then one handed over by a parent process, and
    otherwise one is generated and printed. HANDOVER_VAR is always removed.
    """
    handed_over = environ.pop(HANDOVER_VAR, None)
    settings = load_auth_settings(path, environ)
    if settings.passphrase:
        return settings
    return AuthSettings(
        passphrase=handed_over or _generate_passphrase(path),
        api_token=settings.api_token,
    )


def prepare_for_server(path: Path, environ: MutableMapping) -> None:
    """Check the settings before a server starts, in its parent process.

    With no passphrase configured, generate and print one here and hand it over
    in `environ`, so a reload child keeps the same one.

    Raises:
        AuthConfigError: see load_auth_settings().
    """
    if not load_auth_settings(path, environ).passphrase:
        environ[HANDOVER_VAR] = _generate_passphrase(path)
