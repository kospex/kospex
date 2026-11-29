"""kweb /hotspots/{repo_id}: labels, deleted files and breadcrumb (#518).

The handler is called directly, as in test_unknown_id_404.py.
"""
import re

import pytest
from starlette.requests import Request

import kospex_schema as KospexSchema
import kospex_web as KospexWeb
import kweb2
from kospex_cli import cli
from kospex_query import KospexQuery

REPO = "github.com~acme~api"
GIT = {"_repo_id": REPO, "_git_server": "github.com",
       "_git_owner": "acme", "_git_repo": "api"}
WHEN = "2026-10-01T00:00:00+00:00"


def _add_commit(db, commit_hash, paths):
    db["commits"].insert({
        **GIT, "hash": commit_hash, "author_email": "dev@example.com",
        "committer_email": "dev@example.com", "author_when": WHEN,
        "committer_when": WHEN, "parents": 1, "_files": len(paths),
    })
    for path in paths:
        db["commit_files"].insert({**GIT, "hash": commit_hash, "file_path": path})


def _add_metadata(db, path, language, lines, code, complexity):
    db["file_metadata"].insert({
        **GIT, "hash": "h1", "Provider": path, "Filename": path.split("/")[-1],
        "Language": language, "Lines": lines, "Code": code,
        "Complexity": complexity, "latest": 1,
    })


@pytest.fixture
def db(tmp_path, monkeypatch):
    from kospex.habitat_config import HabitatConfig

    home = tmp_path / "kospex_home"
    home.mkdir()
    monkeypatch.setenv("KOSPEX_HOME", str(home))
    monkeypatch.setenv("KOSPEX_DB", str(home / "kospex.db"))
    HabitatConfig.reset_instance()
    db = KospexSchema.connect_or_create_kospex_db()
    db["repos"].insert(GIT)
    _add_commit(db, "h1", ["CHANGELOG.md", "src/app.py", "src/empty.py",
                           "logo.png", "old/gone.py"])
    monkeypatch.setattr(kweb2, "KospexQuery", lambda *a, **k: KospexQuery(kospex_db=db))
    kweb2.request_cache.clear()
    return db


@pytest.fixture
def synced(db):
    """Metadata for every committed file except old/gone.py."""
    _add_metadata(db, "CHANGELOG.md", "Markdown", 100, 80, 0)
    _add_metadata(db, "src/app.py", "Python", 40, 31, 7)
    _add_metadata(db, "src/empty.py", "Python", 1, 0, 0)
    _add_metadata(db, "logo.png", "PNG", None, None, None)
    return db


def _page(**kwargs):
    request = Request({
        "type": "http", "method": "GET", "path": f"/hotspots/{REPO}",
        "server": ("localhost", 8000), "scheme": "http", "headers": [],
        "query_string": b"", "app": kweb2.app,
    })
    return kweb2.hotspots(request, repo_id=REPO, **kwargs).body.decode()


def _row(html, path):
    """The text of each cell in one file's table row, or None if not listed."""
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S):
        cells = [" ".join(re.sub(r"<[^>]+>", " ", cell).split())
                 for cell in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
        if cells and cells[0].split(" ")[0] == path:
            return cells
    return None


# cells: file, commits, authors, lines, code, complexity, language

def test_complexity_of_a_language_with_no_rules_is_not_rated(synced):
    assert _row(_page(), "CHANGELOG.md")[3:] == ["100", "80", "not rated", "Markdown"]


def test_zero_complexity_in_code_is_shown_as_zero(synced):
    assert _row(_page(), "src/empty.py")[3:] == ["1", "0", "0", "Python"]


def test_a_real_complexity_is_shown(synced):
    assert _row(_page(), "src/app.py")[3:] == ["40", "31", "7", "Python"]


def test_a_file_scc_did_not_count_has_no_none_or_zero(synced):
    assert _row(_page(), "logo.png")[3:] == ["not counted", "not counted", "not rated", "PNG"]


@pytest.mark.parametrize("language,complexity,expected", [
    ("Markdown", 0, None),
    ("JSON", "0", None),
    ("YAML", 3, 3),          # a real number is never hidden
    ("Python", 0, 0),
    ("Python", None, None),
    (None, None, None),
])
def test_rated_complexity(language, complexity, expected):
    assert KospexWeb.rated_complexity(language, complexity) == expected


def test_deleted_files_are_hidden_by_default(synced):
    html = _page()
    assert _row(html, "old/gone.py") is None
    assert "1 deleted file hidden" in " ".join(html.split())
    assert 'href="?deleted=true"' in html


def test_deleted_files_can_be_shown_and_are_marked(synced):
    html = _page(deleted=True)
    row = _row(html, "old/gone.py")
    assert row[0] == "old/gone.py deleted"
    assert row[3:] == ["-", "-", "-", "-"]
    assert "Hide deleted files" in html


def test_without_file_metadata_nothing_is_called_deleted(db):
    html = _page()
    assert _row(html, "old/gone.py")[0] == "old/gone.py"
    assert "No file metadata" in html
    assert "Show deleted files" not in html
    assert "file hidden" not in html


def test_page_names_the_repository_in_a_breadcrumb(synced):
    html = _page()
    assert 'aria-label="Breadcrumb"' in html
    assert f'href="/repo/{REPO}"' in html
    assert 'href="/org/github.com~acme"' in html


def test_hotspot_command_is_removed():
    assert "hotspot" not in cli.commands
