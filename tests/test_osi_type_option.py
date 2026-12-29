"""`krunner osi -type <label>` scans one dependency file type (#578).

The type is a label from the /osi/ summary, found by the same rule the web page
uses (type_label). Each test below pins one way a typed run could do damage:

* it must parse only that type's files, and leave the saved rows of other files alone
  (save_dependencies demotes per repo and file path);
* the per-file outcome record is replaced wholesale by record_outcome(), so a typed
  run must merge into it, keep the examined time, and write none for a repo that was
  never examined (a partial scan must not make -next think the repo is current);
* the CSV export name is built from the scope, so the type has to be in it or
  `-all -type go.mod` overwrites the full -all export;
* -type makes no sense with -next, which works a queue of whole repositories.
"""
import importlib
import json

import pytest
import sqlite_utils
from click.testing import CliRunner

import kospex_schema as KospexSchema
from kospex.assessment_types import AssessmentTypes
from kospex.dependencies.file_types import known_type_labels
from kospex.osi_extract import extract_repo
from kospex.osi_outcomes import EXTRACTED
from kospex.osi_queue import get_outcome, record_outcome

A = "github.com~acme~a"
B = "github.com~acme~b"
LONG_AGO = "2020-01-01T00:00:00Z"


@pytest.fixture
def estate(tmp_path, monkeypatch):
    """Repo A holds two readable manifests of different types; repo B is never examined."""
    from kospex.db.migrator import Migrator
    from kospex.habitat_config import HabitatConfig

    home = tmp_path / "kospex_home"
    home.mkdir()
    code = tmp_path / "code"
    repos = {}
    for repo_id, name in ((A, "a"), (B, "b")):
        repo_dir = code / name
        repo_dir.mkdir(parents=True)
        (repo_dir / "requirements.txt").write_text("requests==2.31.0\n")
        (repo_dir / "package.json").write_text(json.dumps({"dependencies": {"left-pad": "1.3.0"}}))
        repos[repo_id] = repo_dir

    monkeypatch.setenv("KOSPEX_HOME", str(home))
    monkeypatch.setenv("KOSPEX_DB", str(home / "kospex.db"))
    monkeypatch.setenv("KOSPEX_CODE", str(code))
    monkeypatch.chdir(tmp_path)          # the export is also written to the working directory
    HabitatConfig.reset_instance()

    db = KospexSchema.connect_or_create_kospex_db()
    Migrator(db).apply_pending()
    for i, (repo_id, repo_dir) in enumerate(repos.items()):
        owner, repo = repo_id.split("~")[1:]
        db[KospexSchema.TBL_REPOS].insert(
            {"_repo_id": repo_id, "_git_server": "github.com", "_git_owner": owner,
             "_git_repo": repo, "file_path": str(repo_dir)}, pk="_repo_id")
        for j, f in enumerate(["requirements.txt", "package.json"]):
            db[KospexSchema.TBL_FILE_METADATA].insert(
                {"_repo_id": repo_id, "Provider": f, "Filename": f, "hash": f"h{i}{j}",
                 "latest": 1, "tech_type": "|dependencies|"},
                pk=["Provider", "hash", "_repo_id"])
    db.close()

    yield home / "kospex.db", repos
    HabitatConfig.reset_instance()


@pytest.fixture(autouse=True)
def _no_depsdev(monkeypatch):
    from kospex_dependencies import KospexDependencies
    monkeypatch.setattr(
        KospexDependencies, "depsdev_record",
        lambda self, ptype, name, version: {
            "package_name": name, "package_version": version,
            "package_type": ptype, "versions_behind": 0, "advisories": 0,
            "resolution": "resolved", "published_at": "2026-01-01T00:00:00Z",
        })


def _invoke(*args):
    import krunner
    importlib.reload(krunner)
    return CliRunner().invoke(krunner.cli, ["osi", *args])


def _db(path):
    return sqlite_utils.Database(str(path))


def _current_rows(path):
    db = _db(path)
    rows = {(r["_repo_id"], r["file_path"], r["package_name"]): r["package_version"]
            for r in db.query("SELECT _repo_id, file_path, package_name, package_version "
                              "FROM dependency_data WHERE latest = 1")}
    db.close()
    return rows


def test_known_type_labels_are_the_ones_the_summary_shows():
    labels = known_type_labels()
    assert {"go.mod", "package.json", "requirements files"} <= set(labels)
    assert "Unrecognised files" in labels


def test_extract_repo_reads_only_the_chosen_type(estate):
    from kospex_dependencies import KospexDependencies
    from kospex_query import KospexQuery

    path, repos = estate
    db = _db(path)
    rows, outcomes = extract_repo(A, KospexQuery(kospex_db=db),
                                  KospexDependencies(kospex_db=db),
                                  file_type="requirements files")
    db.close()

    assert outcomes == {"requirements.txt": EXTRACTED}
    assert {r["package_name"] for r in rows} == {"requests"}


def test_an_unknown_type_is_refused_and_the_valid_ones_are_listed(estate):
    result = _invoke("-all", "-type", "go.mdo")

    assert result.exit_code == 1
    assert "go.mdo" in result.output
    assert "go.mod" in result.output and "package.json" in result.output


def test_type_cannot_be_combined_with_next(estate):
    result = _invoke("-next", "5", "-type", "go.mod")

    assert result.exit_code == 1
    assert "-type" in result.output and "-next" in result.output


def test_a_typed_run_saves_only_that_types_rows(estate):
    path, _ = estate
    result = _invoke("-all", "-type", "requirements files")

    assert result.exit_code == 0, result.output
    assert {file for _, file, _ in _current_rows(path)} == {"requirements.txt"}


def test_the_type_is_matched_whatever_its_case(estate):
    path, _ = estate
    result = _invoke("-all", "-type", "Requirements Files")

    assert result.exit_code == 0, result.output
    assert {file for _, file, _ in _current_rows(path)} == {"requirements.txt"}


def test_a_typed_run_leaves_other_files_saved_rows_alone(estate):
    path, repos = estate
    _invoke("-all")
    # Changed on disk. If the typed run read it, its saved row would change.
    (repos[A] / "package.json").write_text(json.dumps({"dependencies": {"left-pad": "9.9.9"}}))
    (repos[A] / "requirements.txt").write_text("requests==2.32.0\n")

    result = _invoke("-all", "-type", "requirements files")

    assert result.exit_code == 0, result.output
    rows = _current_rows(path)
    assert rows[(A, "requirements.txt", "requests")] == "==2.32.0"
    assert rows[(A, "package.json", "left-pad")] == "1.3.0"


def test_a_typed_run_merges_into_the_outcome_record_and_keeps_its_time(estate):
    path, _ = estate
    _invoke("-all")
    db = _db(path)
    before = get_outcome(db, A)["files"]
    record_outcome(db, A, {**before, "old/requirements.txt": EXTRACTED}, when=LONG_AGO)
    db.close()

    result = _invoke("-all", "-type", "requirements files")

    assert result.exit_code == 0, result.output
    db = _db(path)
    after = get_outcome(db, A)
    db.close()
    # The other type's entry survives, the vanished file of this type is dropped,
    # and the repo is no fresher than it was: it was only partly scanned.
    assert after["files"] == before
    assert after["examined_at"] == LONG_AGO


def test_a_typed_run_records_nothing_for_a_repo_never_examined(estate):
    path, _ = estate

    result = _invoke("-all", "-type", "requirements files")

    assert result.exit_code == 0, result.output
    db = _db(path)
    recorded = get_outcome(db, A), get_outcome(db, B)
    db.close()
    assert recorded == (None, None)


def test_a_typed_export_never_overwrites_the_full_one(estate):
    full = AssessmentTypes.get_assessments_path(AssessmentTypes.OSI, "all")
    AssessmentTypes.ensure_assessments_dir()
    full.write_text("the full export")

    result = _invoke("-all", "-type", "requirements files")

    assert result.exit_code == 0, result.output
    assert full.read_text() == "the full export"
    typed = AssessmentTypes.get_assessments_path(AssessmentTypes.OSI, "all-requirements-files")
    assert typed.exists() and "requests" in typed.read_text()


def test_a_scoped_typed_run_names_its_export_for_scope_and_type(estate):
    result = _invoke(A, "-type", "package.json")

    assert result.exit_code == 0, result.output
    typed = AssessmentTypes.get_assessments_path(AssessmentTypes.OSI, f"{A}-package-json")
    assert typed.exists() and "left-pad" in typed.read_text()


def test_the_help_says_to_quote_the_label_and_shows_examples():
    """Many labels hold spaces, a `*` or brackets the shell would act on."""
    import krunner
    importlib.reload(krunner)
    result = CliRunner().invoke(krunner.cli, ["osi", "--help"],
                                terminal_width=200, max_content_width=200)

    assert result.exit_code == 0
    assert "Quote the label" in result.output
    assert "-type go.mod" in result.output
    assert "-type 'requirements files'" in result.output
    assert "-type '*.csproj'" in result.output


def test_no_two_file_type_labels_share_an_export_name():
    """The export name keeps only letters and digits of the label, so two labels that
    differ only in punctuation (`*.csproj`, `csproj`) would write one file. This fails
    the day a label is added that collides with another."""
    import krunner
    importlib.reload(krunner)
    names = {}
    for label in known_type_labels():
        names.setdefault(krunner._osi_export_scope("all", label), []).append(label)

    assert {name: labels for name, labels in names.items() if len(labels) > 1} == {}
