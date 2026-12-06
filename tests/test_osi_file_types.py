"""Grouping of dependency files by type for /osi/."""
import dataclasses

import pytest

import kospex_web as KospexWeb
from kospex.dependencies.file_types import dependency_file_types
from kospex.extractors.registry import REGISTRY, Extractor, Kind


def _f(path, repo="s~o~r"):
    return {"_repo_id": repo, "Provider": path}


def _by_label(files):
    return {row["label"]: row for row in dependency_file_types(files)}


def test_every_registry_entry_has_its_own_label():
    labels = [entry.label for entry in REGISTRY]
    assert all(labels)
    assert len(set(labels)) == len(labels)


def test_an_entry_cannot_be_added_without_a_label():
    with pytest.raises(TypeError, match="label"):
        Extractor("new-type", Kind.PACKAGE, bool)
    field = {f.name: f for f in dataclasses.fields(Extractor)}["label"]
    assert field.default is dataclasses.MISSING


def test_csproj_files_form_one_type():
    row = _by_label([_f("src/App.csproj"), _f("src/Api.csproj", "s~o~r2"),
                     _f("t/App.csproj", "s~o~r2")])["*.csproj"]
    assert (row["ecosystem"], row["files"], row["repos"], row["parsed"]) == ("nuget", 3, 2, "yes")
    assert row["names"] == [{"name": "App.csproj", "files": 2, "repos": 2},
                            {"name": "Api.csproj", "files": 1, "repos": 1}]


def test_case_variants_share_a_type():
    row = _by_label([_f("a/Cargo.toml"), _f("b/cargo.toml")])["Cargo.toml"]
    assert row["files"] == 2 and row["repos"] == 1 and row["parsed"] == "no"
    assert sorted(n["name"] for n in row["names"]) == ["Cargo.toml", "cargo.toml"]


def test_monorepo_counts_every_file_and_the_repo_once():
    row = _by_label([_f(f"p{i}/package.json") for i in range(50)])["package.json"]
    assert (row["files"], row["repos"]) == (50, 1)


def test_dockerfile_and_runtime_version_files_say_no_like_the_warning():
    rows = _by_label([_f("Dockerfile"), _f(".nvmrc"), _f(".python-version"), _f(".ruby-version")])
    assert {r["parsed"] for r in rows.values()} == {"no"}
    assert {r["ecosystem"] for r in rows.values()} == {None}


def test_scan_config_and_lockfiles_are_not_a_package_source():
    rows = _by_label([_f("go.sum"), _f(".github/dependabot.yml"), _f("renovate.json"),
                      _f(".pnp.cjs")])
    assert {r["parsed"] for r in rows.values()} == {"not a package source"}
    assert {r["ecosystem"] for r in rows.values()} == {None}


def test_table_says_no_exactly_when_the_warning_counts_the_file():
    names = ["Dockerfile", ".nvmrc", ".python-version", ".ruby-version", "go.sum",
             ".github/dependabot.yml", "renovate.json", ".pnp.cjs", "Cargo.toml",
             "build.sbt", "setup.py", "package.json", "pom.xml", "uv.lock"]
    for name in names:
        files = [_f(name)]
        counted = KospexWeb.unsupported_dependency_files(files) is not None
        (row,) = dependency_file_types(files)
        assert (row["parsed"] == "no") == counted, name
        assert (row["parsed"] == "not a package source") == (
            not counted and row["parsed"] != "yes"), name


def test_unmatched_and_missing_names_form_one_unrecognised_row():
    files = [_f("a/deps.weird"), _f("b/other.list"), {"_repo_id": "s~o~r"}, _f("package.json")]
    result = dependency_file_types(files)
    assert _by_label(files)["Unrecognised files"]["files"] == 3
    assert sum(r["files"] for r in result) == len(files)


def test_sorted_by_files_then_label():
    files = [_f("go.mod"), _f("pom.xml"), _f("package.json"), _f("x/package.json")]
    assert [r["label"] for r in dependency_file_types(files)] == \
        ["package.json", "go.mod", "pom.xml"]
