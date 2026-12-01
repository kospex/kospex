"""Grouping of dependency files by type for /osi/."""
import kospex_web as KospexWeb
from kospex.extractors.registry import REGISTRY


def _f(path, repo="s~o~r"):
    return {"_repo_id": repo, "Provider": path}


def _by_label(files):
    return {row["label"]: row for row in KospexWeb.dependency_file_types(files)}


def test_every_registry_entry_has_a_label():
    assert set(KospexWeb.FILE_TYPE_LABELS) == {e.name for e in REGISTRY}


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


def test_non_package_kinds_are_not_a_package_source():
    rows = _by_label([_f("Dockerfile"), _f("go.sum"), _f(".github/dependabot.yml"), _f(".nvmrc")])
    assert {r["parsed"] for r in rows.values()} == {"not a package source"}
    assert {r["ecosystem"] for r in rows.values()} == {None}


def test_unmatched_and_missing_names_form_one_unrecognised_row():
    files = [_f("a/deps.weird"), _f("b/other.list"), {"_repo_id": "s~o~r"}, _f("package.json")]
    result = KospexWeb.dependency_file_types(files)
    assert _by_label(files)["Unrecognised files"]["files"] == 3
    assert sum(r["files"] for r in result) == len(files)


def test_sorted_by_files_then_label():
    files = [_f("go.mod"), _f("pom.xml"), _f("package.json"), _f("x/package.json")]
    assert [r["label"] for r in KospexWeb.dependency_file_types(files)] == \
        ["package.json", "go.mod", "pom.xml"]
