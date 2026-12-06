"""Counting rules shared by the package pages."""
import pytest

from kospex import package_summary as ps
from kospex.extractors.registry import REGISTRY


def _r(**kw):
    row = {"_repo_id": "s~o~a", "file_path": "package.json", "package_type": "npm",
           "package_name": "left-pad", "package_version": "1.0.0",
           "resolved_version": "1.0.0", "version_kind": "pinned", "version_operator": "",
           "package_use": "direct", "advisories": 0}
    return {**row, **kw}


def test_file_type_sets_name_registry_entries():
    names = {e.name for e in REGISTRY}
    assert ps.LOCKFILE_TYPES <= names and ps.USE_NOT_STATED_TYPES <= ps.LOCKFILE_TYPES


@pytest.mark.parametrize("eco,a,b", [("pypi", "Typing_Extensions", "typing-extensions"),
                                     ("pypi", "zope..interface", "zope-interface"),
                                     ("nuget", "Newtonsoft.Json", "newtonsoft.json")])
def test_spellings_of_one_package_match(eco, a, b):
    assert ps.normalise_name(eco, a) == ps.normalise_name(eco, b)


def test_npm_names_are_not_normalised():
    assert ps.normalise_name("npm", "a_b") != ps.normalise_name("npm", "a-b")


def test_alias_counts_as_its_target():
    row = _r(package_name="react-17", package_version="npm:react@^17",
             resolved_version="17", version_kind="alias")
    assert ps.row_package_name(row) == "react"
    assert ps.version_key(row) == "17"
    assert ps.known_from(row) == "range (lowest)"


def test_range_and_pin_of_one_version_are_one_version():
    rows = [_r(), _r(_repo_id="s~o~b", package_version="^1.0.0", version_kind="caret")]
    assert ps.package_usage(rows)["versions"] == 1


@pytest.mark.parametrize("kw", [{"version_kind": "latest", "package_version": "latest",
                                 "resolved_version": "latest"},
                                {"version_kind": "catalog", "package_version": "catalog:",
                                 "resolved_version": "catalog:"},
                                {"version_kind": "none", "package_version": "",
                                 "resolved_version": ""}])
def test_no_concrete_version_adds_no_version_but_counts_the_usage(kw):
    usage = ps.package_usage([_r(**kw)])
    assert (usage["versions"], usage["usages"], usage["repos"]) == (0, 1, 1)


def test_lookups_off_rows_still_have_a_version():
    row = _r(package_version="^2.1.0", resolved_version="", version_kind="caret")
    assert ps.version_key(row) == "2.1.0"


def test_commit_pseudo_version_is_kept():
    v = "v0.0.0-20221108145951-dde3591e4b3b"
    row = _r(package_type="go", file_path="go.mod", package_version=v,
             resolved_version=v, version_kind="commit")
    assert (ps.version_key(row), ps.known_from(row)) == (v, "exact commit")


def test_first_party_rows_are_counted_only_as_first_party():
    rows = [_r(version_kind="workspace", package_version="workspace:*",
               resolved_version="workspace:*")]
    usage = ps.package_usage(rows)
    assert (usage["repos"], usage["versions"], usage["usages"], usage["first_party"]) == (0, 0, 0, 1)
    assert usage["by_version"] == []


@pytest.mark.parametrize("path,use,expected", [
    ("yarn.lock", "transitive", "not stated"),
    ("a/gradle.lockfile", "transitive", "not stated"),
    ("package-lock.json", "transitive", "transitive"),
    ("package.json", "dev", "dev"),
    ("package.json", None, "direct")])
def test_use_state(path, use, expected):
    assert ps.use_state(_r(file_path=path, package_use=use)) == expected


@pytest.mark.parametrize("kw,expected", [
    ({"file_path": "package-lock.json"}, "lockfile"),
    ({}, "exact pin"),
    ({"file_path": "pom.xml", "package_type": "maven"}, "declared version"),
    ({"file_path": "go.mod", "package_type": "go", "version_kind": "gte",
      "package_version": "v1.2.3", "resolved_version": "v1.2.3"}, "declared version"),
    ({"file_path": "pom.xml", "package_type": "maven",
      "package_version": "[1.0.0]"}, "exact pin"),
    ({"version_kind": "caret", "package_version": "^1.0.0"}, "range (lowest)"),
    ({"version_kind": "latest", "package_version": "latest",
      "resolved_version": "latest"}, "not stated")])
def test_known_from(kw, expected):
    assert ps.known_from(_r(**kw)) == expected


@pytest.mark.parametrize("raw,expected", [(None, None), ("", None), (0, 0), (3, 3)])
def test_unknown_advisories_are_not_zero(raw, expected):
    assert ps.advisory_count(_r(advisories=raw)) == expected


def test_version_table_takes_the_highest_known_advisory_count():
    rows = [_r(advisories=None), _r(_repo_id="s~o~b", advisories=2),
            _r(package_version="2.0.0", resolved_version="2.0.0", advisories=None)]
    versions = ps.package_usage(rows)["by_version"]
    assert [(v["version"], v["repos"], v["advisories"]) for v in versions] == [
        ("1.0.0", 2, 2), ("2.0.0", 1, None)]


def test_a_version_shows_the_publish_date_any_of_its_rows_carry():
    rows = [_r(published_at=""), _r(_repo_id="s~o~b", published_at="2024-05-21"),
            _r(package_version="2.0.0", resolved_version="2.0.0", published_at=None)]
    published = {v["version"]: v["published"] for v in ps.package_usage(rows)["by_version"]}
    assert published == {"1.0.0": "2024-05-21", "2.0.0": None}


def test_unread_files_counts_each_reason_once():
    files = [{"_repo_id": "r", "Provider": p} for p in
             ("package.json", "x/package.json", "y/package.json", "build.sbt",
              "go.sum", "z/package.json")]
    outcomes = {"r": {"package.json": "parse_error", "x/package.json": "empty",
                      "z/package.json": "extracted"}}
    assert ps.unread_files(files, outcomes) == {
        "unreadable": 1, "never_examined": 1, "no_parser": 1, "total": 3}
    assert ps.unread_files(files[1:2], outcomes) is None


@pytest.mark.parametrize("outcome", ["unsupported", "unclassified", "not_a_manifest"])
def test_a_supported_file_with_a_stale_outcome_was_not_read(outcome):
    files = [{"_repo_id": "r", "Provider": "uv.lock"}]
    assert ps.unread_files(files, {"r": {"uv.lock": outcome}}) == {
        "unreadable": 0, "never_examined": 1, "no_parser": 0, "total": 1}


@pytest.mark.parametrize("eco,declared,resolved,kind", [
    ("pypi", "<7", "7", "bounded"),
    ("pypi", "<=5", "5", "bounded"),
    ("pypi", "!=21.1.0", "21.1.0", "excluded"),
    ("pypi", ">4", "4", "gte"),
    ("npm", "<7", "7", "bounded")])
def test_a_bound_that_is_not_a_floor_is_not_a_version(eco, declared, resolved, kind):
    row = _r(package_type=eco, file_path="pyproject.toml", package_version=declared,
             resolved_version=resolved, version_kind=kind, advisories=0)
    assert ps.version_key(row) is None
    assert ps.known_from(row) == "not stated"
    # Any advisory count was looked up for that bound
    assert ps.advisory_count(row) is None


@pytest.mark.parametrize("declared,resolved", [
    (">=1.0,<2", "1.0"), ("<4", "1.0.0"), (">4", "4.0.1"), ("!=2.0,>=1.0", "1.0")])
def test_a_range_whose_lowest_version_is_known_keeps_it(declared, resolved):
    row = _r(package_type="pypi", file_path="pyproject.toml", package_version=declared,
             resolved_version=resolved, version_kind="bounded", advisories=2)
    assert (ps.version_key(row), ps.advisory_count(row)) == (resolved, 2)


def test_package_url_without_an_ecosystem_searches_by_name():
    assert ps.package_url(None, None, "requests") == \
        "/dependencies/package/?name=requests"
