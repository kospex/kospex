"""The last commit shown on /dependencies/{repo_id}?file_path=."""
import pytest
from starlette.requests import Request

import kospex_schema as KospexSchema
import kweb2
from package_fixtures import A, B, build


@pytest.fixture
def db(tmp_path, monkeypatch):
    database = build(tmp_path, monkeypatch)

    def commit(repo_id, sha, when, author, committer, path="package.json"):
        database[KospexSchema.TBL_COMMITS].insert(
            {"hash": sha, "_repo_id": repo_id, "committer_when": when,
             "author_email": author, "committer_email": committer})
        database[KospexSchema.TBL_COMMIT_FILES].insert(
            {"hash": sha, "_repo_id": repo_id, "file_path": path, "committer_when": when})

    commit(A, "older", "2026-03-02T09:00:00+10:00", "old@example.com", "old@example.com")
    commit(A, "newest", "2026-03-02T01:00:00+00:00", "<b>@example.com", "merge@example.com")
    commit(A, "other", "2026-04-01T00:00:00+00:00", "x@example.com", "x@example.com", "go.mod")
    commit(B, "elsewhere", "2026-05-01T00:00:00+00:00", "y@example.com", "y@example.com")

    def current(repo_id, path, sha, latest=1):
        database[KospexSchema.TBL_FILE_METADATA].insert(
            {"Provider": path, "hash": sha, "_repo_id": repo_id, "latest": latest})

    # file_metadata names each file's own last commit. A file with no commit of its
    # own is recorded against the repo's HEAD, which never changed it.
    current(A, "package.json", "newest")
    current(A, "uncommitted.json", "other")
    return database


def _html(id, file_path=None):
    request = Request({"type": "http", "method": "GET", "path": f"/dependencies/{id}",
                       "headers": [], "query_string": b"", "app": kweb2.app})
    return kweb2.dependencies(request, id=id, file_path=file_path).body.decode()


def test_file_view_shows_that_files_last_commit(db):
    block = _html(A, "package.json").split('id="last_commit"')[1].split("</p>")[0]
    assert "2026-03-02T01:00:00+00:00" in block
    assert "&lt;b&gt;@example.com" in block and "merge@example.com" in block
    assert "old@example.com" not in block


def test_author_email_links_to_the_developer_page(db):
    block = _html(A, "package.json").split('id="last_commit"')[1].split("</p>")[0]
    assert 'href="/developer/?author_email=%3Cb%3E%40example.com"' in block


@pytest.mark.parametrize("email", [
    '"><script>alert(1)</script>@example.com', "a&b=c#d+e@example.com",
    "javascript:alert(1)", "x@example.com' onmouseover='alert(1)"])
def test_a_hostile_author_email_cannot_break_out_of_the_link(db, email):
    db[KospexSchema.TBL_COMMITS].update((A, "newest"), {"author_email": email})
    html = _html(A, "package.json")
    block = html.split('id="last_commit"')[1].split("</p>")[0]
    assert "alert(1)</script>" not in html and "<script>alert" not in html
    assert "<script" not in block and "onmouseover='" not in block
    href = block.split('href="')[1].split('"')[0]
    assert href.startswith("/developer/?author_email=")
    assert not set(href.split("=", 1)[1]) & set("\"'<>&# ")


def test_file_with_no_commits_says_so(db):
    block = _html(A, "no/such.json").split('id="last_commit"')[1].split("</p>")[0]
    assert "not found" in block


def test_a_file_recorded_against_head_is_not_given_the_head_commit(db):
    block = _html(A, "uncommitted.json").split('id="last_commit"')[1].split("</p>")[0]
    assert "not found" in block and "x@example.com" not in block


def test_unfiltered_view_has_no_last_commit(db):
    assert 'id="last_commit"' not in _html(A)
