"""Filter, sort and page the files of one dependency file type for /osi/?type=."""
import pytest

from kospex import osi_files
from kospex.dependencies.file_types import dependency_file_types, type_label


def _f(path, repo="r1", when="2026-01-01", days=10, status="Active", extracted=True):
    return {"_repo_id": f"s~o~{repo}", "_git_repo": repo, "Provider": path,
            "committer_when": when, "days_ago": days, "status": status, "extracted": extracted}


FILES = [
    _f("package.json", "alpha", "2026-03-01", 5),
    _f("web/package.json", "alpha", "2025-01-01", 400, "Unmaintained", False),
    _f("package.json", "beta", "2026-02-01", 30, "Active"),
    _f("Cargo.toml", "gamma", days=200, status="Stale"),
    _f("sub/cargo.toml", "gamma", days=90, status="Aging"),
    _f("App.csproj", "delta"),
]


def test_a_type_is_the_label_the_summary_shows():
    labels = {row["label"] for row in dependency_file_types(FILES)}
    assert {type_label(f["Provider"]) for f in FILES} == labels


def test_type_filter_matches_the_summary_counts():
    for row in dependency_file_types(FILES):
        assert len(osi_files.files_of(FILES, label=row["label"])) == row["files"]


def test_filename_matches_the_exact_base_name_so_case_variants_stay_apart():
    cargo = osi_files.files_of(FILES, label="Cargo.toml", filename="Cargo.toml")
    assert [f["Provider"] for f in cargo] == ["Cargo.toml"]
    assert len(osi_files.files_of(FILES, label="Cargo.toml")) == 2


def test_filename_alone_filters_across_types():
    assert len(osi_files.files_of(FILES, filename="package.json")) == 3


def test_text_matches_repository_or_path_ignoring_case():
    assert len(osi_files.files_of(FILES, label="package.json", text="WEB/")) == 1
    assert len(osi_files.files_of(FILES, label="package.json", text="beta")) == 1
    assert osi_files.files_of(FILES, label="package.json", text="nothing") == []


def test_default_sort_is_days_ago_smallest_first_and_unknown_days_go_last():
    rows = FILES + [_f("package.json", "zeta", days=None)]
    got = osi_files.sorted_files(osi_files.files_of(rows, label="package.json"))
    assert [f["days_ago"] for f in got] == [5, 30, 400, None]


@pytest.mark.parametrize("sort", list(osi_files.FILE_SORTS))
def test_every_column_sorts(sort):
    rows = osi_files.files_of(FILES, label="package.json")
    assert len(osi_files.sorted_files(rows, sort, "asc")) == 3
    assert len(osi_files.sorted_files(rows, sort, "desc")) == 3


def test_repository_and_file_sort_by_name():
    rows = osi_files.files_of(FILES, label="package.json")
    assert [f["_git_repo"] for f in osi_files.sorted_files(rows, "repo", "asc")][-1] == "beta"
    assert [f["_git_repo"] for f in osi_files.sorted_files(rows, "repo", "desc")][0] == "beta"
    assert osi_files.sorted_files(rows, "file", "asc")[0]["Provider"] == "package.json"


def test_order_flips_the_default_direction():
    rows = osi_files.files_of(FILES, label="package.json")
    assert osi_files.sorted_files(rows, "days_ago", "desc")[0]["days_ago"] == 400
    assert osi_files.sorted_files(rows, "last_commit")[0]["committer_when"] == "2026-03-01"


def test_a_bad_sort_or_order_is_refused():
    with pytest.raises(ValueError):
        osi_files.sorted_files(FILES, "nope")
    with pytest.raises(ValueError):
        osi_files.sorted_files(FILES, "repo", "sideways")


def test_paging_clamps_and_reports_where_it_is():
    rows = [_f("package.json", f"r{i}") for i in range(250)]
    assert osi_files.page_of(rows, 1)["last"] == 100
    last = osi_files.page_of(rows, 99)
    assert (last["page"], last["pages"], last["first"], last["last"]) == (3, 3, 201, 250)


def test_csv_has_every_column_and_says_yes_or_no():
    got = osi_files.csv_rows([_f("package.json", "alpha", extracted=False)])
    assert list(got[0]) == osi_files.CSV_FIELDS
    assert got[0]["extracted"] == "no" and got[0]["repo"] == "alpha"


def test_url_drops_empty_options_and_keeps_the_scope():
    assert osi_files.osi_files_url(None) == "/osi/"
    assert osi_files.osi_files_url("github.com~acme", type="*.csproj", page="") == \
        "/osi/github.com~acme?type=%2A.csproj"
    url = osi_files.osi_files_url("s~o~r", type="package.json", filename="a b.json")
    assert "type=package.json" in url and "filename=a+b.json" in url
