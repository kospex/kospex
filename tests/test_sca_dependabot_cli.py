"""`kospex sca -dependabot FILE -out OUT`: enrich a Dependabot JSONL file.

The lookup layer is the Task 1 StubDeps, swapped in for `kospex_cli.kospex`,
so no network is used.
"""
import json
import re

import pytest
from click.testing import CliRunner

import kospex_cli
from test_dependabot_enrich import StubDeps, _alert


@pytest.fixture
def run(monkeypatch, tmp_path):
    monkeypatch.delenv("KOSPEX_DEPS_ENRICH", raising=False)
    monkeypatch.delenv("REQUESTS_CA_BUNDLE", raising=False)
    monkeypatch.delenv("CURL_CA_BUNDLE", raising=False)
    stub = StubDeps()
    monkeypatch.setattr(kospex_cli.kospex, "dependencies", stub)

    def _run(args):
        return CliRunner().invoke(kospex_cli.cli, ["sca", *args])
    _run.stub = stub
    return _run


@pytest.fixture
def paths(tmp_path):
    src = tmp_path / "alerts.jsonl"
    src.write_text("\n".join(json.dumps(a) for a in (
        _alert(), _alert(package_ecosystem="nosuch"), _alert(package_name="other"))) + "\n")
    return src, tmp_path / "out.jsonl"


def _rows(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_requires_out(run, paths):
    src, out = paths
    r = run(["-dependabot", str(src)])
    assert r.exit_code == 2
    assert "-out" in r.output
    assert not out.exists()
    assert run.stub.calls["release_list"] == []


@pytest.mark.parametrize("extra", [
    ["-json"], ["-scope", "all"], ["-save"], ["-package", "npm:cookie"],
    ["-repo", "."], ["FILE"],
])
def test_refused_with_json_scope_save_package_repo_file(run, paths, extra, tmp_path):
    src, out = paths
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    extra = [str(src) if a == "FILE" else str(repo) if a == "." else a for a in extra]
    r = run(["-dependabot", str(src), "-out", str(out), *extra])
    assert r.exit_code == 2
    assert "-dependabot cannot be used with" in r.output
    assert not out.exists()
    assert run.stub.calls["release_list"] == []


def test_osv_is_refused_with_dependabot(run, paths):
    """-osv belongs to -package; with -dependabot it gets that option's own usage error
    (both options were merged into `sca` from separate branches)."""
    src, out = paths
    r = run(["-dependabot", str(src), "-out", str(out), "-osv"])
    assert r.exit_code == 2
    assert "-osv only applies to -package" in r.output
    assert not out.exists()
    assert run.stub.calls["release_list"] == []


def test_default_scope_not_refused(run, paths):
    src, out = paths
    r = run(["-dependabot", str(src), "-out", str(out)])
    assert r.exit_code == 0, r.output
    assert out.exists()


def test_lookups_off_requires_enrich(run, paths, monkeypatch):
    src, out = paths
    monkeypatch.setenv("KOSPEX_DEPS_ENRICH", "false")
    r = run(["-dependabot", str(src), "-out", str(out)])
    assert r.exit_code == 1
    assert "Add -enrich" in r.stderr
    assert "-dependabot looks alerts up on deps.dev" in r.stderr
    assert not out.exists()


def test_lookups_off_with_enrich_runs(run, paths, monkeypatch):
    src, out = paths
    monkeypatch.setenv("KOSPEX_DEPS_ENRICH", "false")
    r = run(["-dependabot", str(src), "-out", str(out), "-enrich"])
    assert r.exit_code == 0, r.stderr
    assert len(_rows(out)) == 3


def test_env_true_without_flag_runs(run, paths, monkeypatch):
    src, out = paths
    monkeypatch.setenv("KOSPEX_DEPS_ENRICH", "true")
    r = run(["-dependabot", str(src), "-out", str(out)])
    assert r.exit_code == 0, r.stderr
    assert len(_rows(out)) == 3


def test_bad_input_exit_1_names_line(run, tmp_path):
    src = tmp_path / "bad.jsonl"
    src.write_text(json.dumps(_alert()) + "\n{not json\n")
    out = tmp_path / "out.jsonl"
    r = run(["-dependabot", str(src), "-out", str(out)])
    assert r.exit_code == 1
    assert "line 2" in r.stderr
    assert "not written" in r.stderr
    assert not out.exists()


def test_out_equals_in_exits_1(run, paths):
    src, _ = paths
    before = src.read_text()
    r = run(["-dependabot", str(src), "-out", str(src)])
    assert r.exit_code == 1
    assert "differ" in r.stderr
    assert src.read_text() == before


def test_summary_on_stderr_counts_statuses(run, paths):
    src, out = paths
    r = run(["-dependabot", str(src), "-out", str(out)])
    assert r.exit_code == 0, r.stderr
    assert r.stdout == ""
    lines = r.stderr.splitlines()
    assert f"Wrote 3 alerts to {out}" in lines
    status_lines = [ln for ln in lines if ln.startswith("  ")]
    assert any("unsupported_ecosystem" in ln and "1" in ln for ln in status_lines)
    assert any("ok" in ln and "2" in ln for ln in status_lines)
    assert [ln.split()[0] for ln in status_lines] == sorted(
        ln.split()[0] for ln in status_lines)
    assert [row["sca_status"] for row in _rows(out)] == [
        "ok", "unsupported_ecosystem", "ok"]


@pytest.mark.parametrize("first", [
    _alert(package_ecosystem="nosuch"), _alert(),
], ids=["unsupported_first_row", "normal_first_row"])
def test_invalid_private_setting_fails_before_any_work(run, tmp_path, monkeypatch, first):
    from kospex.habitat_config import HabitatConfig
    src = tmp_path / "a.jsonl"
    src.write_text(json.dumps(first) + "\n" + json.dumps(_alert()) + "\n")
    out = tmp_path / "out.jsonl"
    monkeypatch.setenv("KOSPEX_DEPS_PRIVATE", "npm:*bad")
    HabitatConfig.reset_instance()
    try:
        r = run(["-dependabot", str(src), "-out", str(out)])
    finally:
        monkeypatch.delenv("KOSPEX_DEPS_PRIVATE")
        HabitatConfig.reset_instance()
    assert r.exit_code == 1
    assert "KOSPEX_DEPS_PRIVATE" in r.stderr
    assert not out.exists()
    assert all(not calls for calls in run.stub.calls.values())


def test_valid_private_setting_yields_private_skipped(run, paths, monkeypatch):
    from kospex.habitat_config import HabitatConfig
    src, out = paths
    monkeypatch.setenv("KOSPEX_DEPS_PRIVATE", "maven:com.example")
    HabitatConfig.reset_instance()
    run.stub.permitted = (False, "KOSPEX_DEPS_PRIVATE npm:cookie")
    try:
        r = run(["-dependabot", str(src), "-out", str(out)])
    finally:
        monkeypatch.delenv("KOSPEX_DEPS_PRIVATE")
        HabitatConfig.reset_instance()
    assert r.exit_code == 0, r.stderr
    assert "private_skipped" in [row["sca_status"] for row in _rows(out)]


def test_unwritable_out_exits_1_without_traceback(run, paths, tmp_path):
    src, _ = paths
    out = tmp_path / "missing_dir" / "out.jsonl"
    r = run(["-dependabot", str(src), "-out", str(out)])
    assert r.exit_code == 1
    assert str(out) in r.stderr
    assert "Traceback" not in r.stderr
    assert not isinstance(r.exception, OSError)
    assert not out.exists()


def test_start_line_names_the_alert_count_and_file(run, paths):
    src, out = paths
    r = run(["-dependabot", str(src), "-out", str(out)])
    assert r.exit_code == 0, r.stderr
    assert r.stderr.splitlines()[0] == f"Enriching 3 alerts from {src}..."


def test_progress_line_shows_the_total(run, paths, monkeypatch):
    src, out = paths
    src.write_text("\n".join(json.dumps(_alert()) for _ in range(25)) + "\n")
    r = run(["-dependabot", str(src), "-out", str(out)])
    assert "25 of 25 alerts enriched..." in r.stderr.splitlines()


def test_a_dot_per_network_request_only_on_a_terminal(run, paths, monkeypatch):
    src, out = paths
    src.write_text("\n".join(json.dumps(_alert(package_name=f"pkg{i}")) for i in range(25)) + "\n")
    query = kospex_cli.kospex.dependencies.kospex_query

    # The stub's release_list stands in for the network: fire the hook as the
    # real url_request_with_status does for a fetch (not for a cache hit).
    real = run.stub.release_list
    def fetching(*args, **kwargs):
        query.on_fetch()
        return real(*args, **kwargs)
    monkeypatch.setattr(run.stub, "release_list", fetching)

    r = run(["-dependabot", str(src), "-out", str(out)])
    assert "25 of 25 alerts enriched..." in r.stderr.splitlines()   # no dots: not a terminal

    monkeypatch.setattr("rich.console.Console.is_terminal", property(lambda self: True))
    r = run(["-dependabot", str(src), "-out", str(out), "-overwrite"])
    assert r.exit_code == 0, r.stderr
    plain = re.sub(r"\x1b\[[0-9;]*m", "", r.stderr)    # rich colours the numbers
    lines = plain.splitlines()
    at = next(i for i, ln in enumerate(lines) if "25 of 25 alerts enriched..." in ln)
    # the dots end their own line, and the message starts on the next one
    assert lines[at] == "25 of 25 alerts enriched..."
    assert set(lines[at - 1]) == {"."} and len(lines[at - 1]) >= 25   # a dot per alert
    assert query.on_fetch is None


def test_dot_line_is_ended_before_an_error(run, tmp_path, monkeypatch):
    src = tmp_path / "bad.jsonl"
    src.write_text(json.dumps(_alert()) + "\n{not json\n")
    monkeypatch.setattr("rich.console.Console.is_terminal", property(lambda self: True))
    query = kospex_cli.kospex.dependencies.kospex_query
    real = run.stub.release_list
    def fetching(*args, **kwargs):
        query.on_fetch()
        return real(*args, **kwargs)
    monkeypatch.setattr(run.stub, "release_list", fetching)
    r = run(["-dependabot", str(src), "-out", str(tmp_path / "o.jsonl")])
    assert r.exit_code == 1
    error = [ln for ln in r.stderr.splitlines() if "Error:" in ln]
    assert error and not error[0].lstrip("\x1b[0123456789;m").startswith(".")
