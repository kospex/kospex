"""kweb auth settings and the auth file (kospex.web_auth)."""
import os
import stat

import pytest

import kospex_utils as KospexUtils
from kospex import web_auth
from kospex.habitat_config import HabitatConfig

posix_only = pytest.mark.skipif(os.name == "nt", reason="POSIX file permissions")
IS_ROOT = hasattr(os, "geteuid") and os.geteuid() == 0

PASSPHRASE = "KOSPEX_WEB_PASSPHRASE"
TOKEN = "KOSPEX_API_TOKEN"


@pytest.fixture
def auth_path(tmp_path):
    return tmp_path / "kospex.auth.env"


def write_auth(path, text, mode=0o600):
    path.write_text(text, encoding="utf-8")
    path.chmod(mode)


def mode_of(path):
    return stat.S_IMODE(path.stat().st_mode)


@posix_only
def test_creates_a_commented_file_with_mode_600(auth_path):
    assert web_auth.ensure_auth_file(auth_path) is True
    assert mode_of(auth_path) == 0o600
    text = auth_path.read_text(encoding="utf-8")
    assert text == web_auth.DEFAULT_AUTH_ENV
    lines = [line for line in text.splitlines() if line.strip()]
    assert lines and all(line.startswith("#") for line in lines)
    assert web_auth.load_auth_settings(auth_path, {}) == web_auth.AuthSettings(None, None)


@posix_only
def test_never_overwrites_or_repermissions(auth_path):
    write_auth(auth_path, "mine\n", 0o400)
    assert web_auth.ensure_auth_file(auth_path) is False
    assert auth_path.read_text(encoding="utf-8") == "mine\n"
    assert mode_of(auth_path) == 0o400


def test_environment_beats_the_file(auth_path):
    write_auth(auth_path, f"{PASSPHRASE}=from-the-file\n{TOKEN}={'f' * 32}\n")
    settings = web_auth.load_auth_settings(
        auth_path, {PASSPHRASE: "from-the-env", TOKEN: "e" * 32})
    assert settings == web_auth.AuthSettings("from-the-env", "e" * 32)


@pytest.mark.parametrize("empty", ["", "   "])
def test_empty_environment_value_falls_back_to_file(auth_path, empty):
    write_auth(auth_path, f"{PASSPHRASE}=from-the-file\n")
    settings = web_auth.load_auth_settings(auth_path, {PASSPHRASE: empty})
    assert settings.passphrase == "from-the-file"


def test_values_are_stripped_and_empty_is_unset(auth_path):
    write_auth(auth_path, f'{PASSPHRASE}="  padded phrase  "\n{TOKEN}=\n')
    assert web_auth.load_auth_settings(auth_path, {}) == web_auth.AuthSettings(
        "padded phrase", None)
    assert web_auth.load_auth_settings(
        auth_path, {PASSPHRASE: "  from-the-env \n"}).passphrase == "from-the-env"


def test_missing_file_is_not_an_error(auth_path):
    assert web_auth.load_auth_settings(auth_path, {}) == web_auth.AuthSettings(None, None)


def test_export_prefix_and_quotes_are_parsed(auth_path):
    write_auth(auth_path, f"export {PASSPHRASE}='quoted phrase'\n"
                          f'export {TOKEN}="{"t" * 32}"\n')
    assert web_auth.load_auth_settings(auth_path, {}) == web_auth.AuthSettings(
        "quoted phrase", "t" * 32)


@pytest.mark.parametrize("line,expected", [
    (f"{PASSPHRASE}='pa${{HOME}}phrase'\n", "pa${HOME}phrase"),
    (f"{PASSPHRASE}=pa${{HOME}}phrase\n", "pa${HOME}phrase"),
    (f"{PASSPHRASE}=${{KOSPEX_TEST_UNSET_VAR}}abcdefgh\n", "${KOSPEX_TEST_UNSET_VAR}abcdefgh"),
])
def test_auth_file_values_are_not_interpolated(auth_path, monkeypatch, line, expected):
    monkeypatch.setenv("HOME", "/should/not/appear")
    monkeypatch.delenv("KOSPEX_TEST_UNSET_VAR", raising=False)
    write_auth(auth_path, line)
    assert web_auth.load_auth_settings(auth_path, {}).passphrase == expected


def test_kospex_env_still_interpolates(tmp_path, monkeypatch):
    from kospex.habitat_config import read_env_file
    monkeypatch.setenv("KOSPEX_TEST_BASE", "/base")
    path = tmp_path / "kospex.env"
    path.write_text("KOSPEX_CODE=${KOSPEX_TEST_BASE}/code\n")
    assert read_env_file(path) == {"KOSPEX_CODE": "/base/code"}
    assert read_env_file(path, interpolate=False) == {
        "KOSPEX_CODE": "${KOSPEX_TEST_BASE}/code"}


@posix_only
def test_chmod_hint_quotes_the_path(tmp_path):
    directory = tmp_path / "my home"
    directory.mkdir()
    path = directory / "kospex.auth.env"
    write_auth(path, f"{PASSPHRASE}=from-the-file\n", 0o644)
    with pytest.raises(web_auth.AuthConfigError) as error:
        web_auth.load_auth_settings(path, {})
    assert f"Run: chmod 600 '{path}'" in str(error.value)


def test_file_values_are_not_put_in_os_environ(auth_path, monkeypatch):
    monkeypatch.delenv(PASSPHRASE, raising=False)
    monkeypatch.delenv(TOKEN, raising=False)
    monkeypatch.delenv(web_auth.HANDOVER_VAR, raising=False)
    write_auth(auth_path, f"{PASSPHRASE}=from-the-file\n{TOKEN}={'f' * 32}\n")
    web_auth.resolve_settings(auth_path, os.environ)
    web_auth.prepare_for_server(auth_path, os.environ)
    assert PASSPHRASE not in os.environ
    assert TOKEN not in os.environ


def test_settings_repr_hides_the_secrets():
    text = repr(web_auth.AuthSettings("secret-phrase", "s" * 32))
    assert "secret-phrase" not in text and "s" * 32 not in text


@posix_only
@pytest.mark.parametrize("mode", [0o640, 0o604, 0o644])
def test_group_or_other_access_is_refused(auth_path, mode):
    write_auth(auth_path, f"{PASSPHRASE}=from-the-file\n", mode)
    with pytest.raises(web_auth.AuthConfigError) as error:
        web_auth.load_auth_settings(auth_path, {PASSPHRASE: "from-the-env"})
    assert "chmod 600" in str(error.value)
    assert str(auth_path) in str(error.value)
    assert "from-the-file" not in str(error.value)


@posix_only
def test_400_is_accepted(auth_path):
    write_auth(auth_path, f"{PASSPHRASE}=from-the-file\n", 0o400)
    assert web_auth.load_auth_settings(auth_path, {}).passphrase == "from-the-file"


@posix_only
@pytest.mark.parametrize("kind", ["no-access", "not-utf8", "directory"])
def test_unreadable_file_is_a_config_error(auth_path, kind):
    if kind == "no-access":
        if IS_ROOT:
            pytest.skip("root can read a mode 000 file")
        write_auth(auth_path, f"{PASSPHRASE}=from-the-file\n", 0o000)
    elif kind == "not-utf8":
        auth_path.write_bytes(b"\xff\xfe")
        auth_path.chmod(0o600)
    else:
        auth_path.mkdir(mode=0o700)
    with pytest.raises(web_auth.AuthConfigError) as error:
        web_auth.load_auth_settings(auth_path, {})
    assert str(auth_path) in str(error.value)


@pytest.mark.parametrize("name,minimum", [(PASSPHRASE, 8), (TOKEN, 32)])
@pytest.mark.parametrize("source", ["environment", "file"])
def test_short_passphrase_and_token_are_refused(auth_path, name, minimum, source):
    def load(value):
        if source == "environment":
            return web_auth.load_auth_settings(auth_path, {name: value})
        write_auth(auth_path, f"{name}={value}\n")
        return web_auth.load_auth_settings(auth_path, {})

    short = "1234567" if name == PASSPHRASE else "x" * 31
    with pytest.raises(web_auth.AuthConfigError) as error:
        load(short)
    assert short not in str(error.value)
    assert name in str(error.value)
    assert load("y" * minimum)


def test_resolve_generates_and_prints_with_the_file_path(auth_path, capsys):
    settings = web_auth.resolve_settings(auth_path, {})
    assert len(settings.passphrase) == 22
    assert settings.api_token is None
    assert capsys.readouterr().out == (
        "No passphrase configured. For this run only:\n"
        f"    {settings.passphrase}\n"
        f"To set your own, edit {auth_path}\n")
    assert not auth_path.exists()


def test_resolve_prints_nothing_when_configured(auth_path, capsys):
    settings = web_auth.resolve_settings(
        auth_path, {PASSPHRASE: "from-the-env", TOKEN: "e" * 32})
    assert settings == web_auth.AuthSettings("from-the-env", "e" * 32)
    assert capsys.readouterr() == ("", "")


def test_handover_is_used_silently_and_removed_from_environ(auth_path, capsys):
    environ = {web_auth.HANDOVER_VAR: "handed-over-phrase"}
    assert web_auth.resolve_settings(auth_path, environ).passphrase == "handed-over-phrase"
    assert web_auth.HANDOVER_VAR not in environ
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize("handed_over", ["", "   ", "1234567"])
def test_short_handover_is_ignored(auth_path, capsys, handed_over):
    environ = {web_auth.HANDOVER_VAR: handed_over}
    passphrase = web_auth.resolve_settings(auth_path, environ).passphrase
    assert len(passphrase) == 22
    assert web_auth.HANDOVER_VAR not in environ
    assert capsys.readouterr().out.count(passphrase) == 1


def test_configured_passphrase_beats_handover(auth_path, capsys):
    environ = {web_auth.HANDOVER_VAR: "handed-over-phrase", PASSPHRASE: "from-the-env"}
    assert web_auth.resolve_settings(auth_path, environ).passphrase == "from-the-env"
    assert web_auth.HANDOVER_VAR not in environ
    assert capsys.readouterr() == ("", "")


def test_prepare_for_server_prints_once_and_sets_handover(auth_path, capsys):
    environ = {}
    web_auth.prepare_for_server(auth_path, environ)
    passphrase = environ[web_auth.HANDOVER_VAR]
    assert len(passphrase) == 22
    assert PASSPHRASE not in environ
    assert capsys.readouterr().out.count(passphrase) == 1

    assert web_auth.resolve_settings(auth_path, environ).passphrase == passphrase
    assert capsys.readouterr() == ("", "")


def test_prepare_for_server_sets_nothing_when_configured(auth_path, capsys):
    write_auth(auth_path, f"{PASSPHRASE}=from-the-file\n")
    environ = {}
    web_auth.prepare_for_server(auth_path, environ)
    assert environ == {}
    assert capsys.readouterr() == ("", "")


@pytest.fixture
def home(tmp_path, monkeypatch):
    for name in HabitatConfig.PATH_SETTINGS:
        monkeypatch.delenv(name, raising=False)
    home = tmp_path / "kospex-home"
    monkeypatch.setenv("KOSPEX_HOME", str(home))
    monkeypatch.setenv("KOSPEX_CODE", str(tmp_path))
    HabitatConfig.reset_instance()
    return home


def test_auth_file_is_in_kospex_home(home):
    assert HabitatConfig.get_instance().auth_file == home / "kospex.auth.env"


def test_init_creates_the_file_in_an_existing_home(home):
    home.mkdir()
    status = KospexUtils.init(setup_logging=False)
    auth_file = home / "kospex.auth.env"
    assert auth_file.read_text(encoding="utf-8") == web_auth.DEFAULT_AUTH_ENV
    assert str(auth_file) in status["directories_created"]

    again = KospexUtils.init(setup_logging=False)
    assert str(auth_file) not in again["directories_created"]


def test_init_warns_and_continues_if_it_cannot(home, monkeypatch):
    def refuse(path):
        raise OSError("read-only file system")

    monkeypatch.setattr(web_auth, "ensure_auth_file", refuse)
    status = KospexUtils.init(setup_logging=False)
    assert any("kospex.auth.env" in warning for warning in status["warnings"])
    assert status["errors"] == []
    assert (home / "logs").is_dir()


def test_init_without_create_directories_creates_nothing(home):
    home.mkdir()
    KospexUtils.init(create_directories=False, setup_logging=False)
    assert list(home.iterdir()) == []
