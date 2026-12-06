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


def test_outcomes_by_repo(kq):
    assert kq.extraction_outcomes({})[A] == {"package.json": "extracted"}
    assert kq.extraction_outcomes({"repo_id": B}) == {}
