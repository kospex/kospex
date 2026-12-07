"""KospexQuery.package_rows() and extraction_outcomes()."""
import pytest

from package_fixtures import A, B, C, query


@pytest.fixture
def kq(tmp_path, monkeypatch):
    return query(tmp_path, monkeypatch)


def test_rows_for_every_spelling_of_a_pypi_name(kq):
    assert {r["package_name"] for r in kq.package_rows({}, "pypi", "typing-extensions")} == \
        {"typing_extensions", "Typing.Extensions"}


def test_alias_rows_belong_to_the_target_not_the_alias(kq):
    assert [r["package_name"] for r in kq.package_rows({}, "npm", "react")] == ["react", "react-17"]
    assert kq.package_rows({}, "npm", "react-17") == []


def test_same_name_in_another_ecosystem_is_another_package(kq):
    assert {r["package_type"] for r in kq.package_rows({}, "npm", "requests")} == {"npm"}


def test_rows_from_deleted_files_are_left_out_but_unrecorded_files_kept(kq):
    paths = {r["file_path"] for r in kq.package_rows({}, "npm", "lodash")}
    assert paths == {"package.json", "saved-by-sca/package.json"}


def test_superseded_rows_are_left_out(kq):
    rows = kq.package_rows({}, "npm", "lodash")
    assert rows and all(r["latest"] == 1 for r in rows)


@pytest.mark.parametrize("scope,repos", [
    ({"repo_id": A}, {A}),
    ({"org_key": "github.com~acme"}, {A, B}),
    ({"server": "gitlab.com"}, {C})])
def test_scopes(kq, scope, repos):
    assert {r["_repo_id"] for r in kq.package_rows(scope, "npm", "express")} == repos


@pytest.mark.parametrize("ecosystem", ["npm", "pypi", "maven"])
def test_developer_scope_is_refused(kq, ecosystem):
    with pytest.raises(ValueError):
        kq.package_rows({"author_email": "a@example.com"}, ecosystem, "express")
    with pytest.raises(ValueError):
        kq.extraction_outcomes({"author_email": "a@example.com"})


INVENTORY_COLUMNS = {"_repo_id", "file_path", "package_type", "package_name",
                     "package_version", "resolved_version", "version_kind",
                     "version_operator", "package_use"}


def test_inventory_has_every_current_row_and_no_superseded_one(kq):
    rows = kq.package_inventory({})
    assert {r["package_type"] for r in rows} >= {"npm", "pypi"}
    assert not [r for r in rows if r["package_name"] == "lodash"
                and r["package_version"] == "0.9.0"]
    assert {r["_repo_id"] for r in rows} == {A, B, C}


def test_inventory_leaves_out_deleted_files_but_keeps_unrecorded_ones(kq):
    paths = {r["file_path"] for r in kq.package_inventory({}) if r["package_name"] == "lodash"}
    assert paths == {"package.json", "saved-by-sca/package.json"}


@pytest.mark.parametrize("scope,repos", [
    ({"repo_id": A}, {A}),
    ({"org_key": "github.com~acme"}, {A, B}),
    ({"server": "gitlab.com"}, {C})])
def test_inventory_scopes(kq, scope, repos):
    assert {r["_repo_id"] for r in kq.package_inventory(scope)} == repos


def test_inventory_refuses_a_developer_scope(kq):
    with pytest.raises(ValueError):
        kq.package_inventory({"author_email": "a@example.com"})


def test_inventory_carries_only_the_columns_the_rules_read(kq):
    from kospex import package_summary as ps
    rows = kq.package_inventory({})
    assert {frozenset(r) for r in rows} == {frozenset(INVENTORY_COLUMNS)}
    for row in rows:       # every rule runs on a row with just these columns
        ps.is_first_party(row), ps.row_package_name(row), ps.version_key(row), ps.use_state(row)


def test_outcomes_by_repo(kq):
    assert kq.extraction_outcomes({})[A] == {"package.json": "extracted"}
    assert kq.extraction_outcomes({"repo_id": B}) == {}
