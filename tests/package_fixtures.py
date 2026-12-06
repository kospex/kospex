"""A small database for the package pages, built through production code."""
import kospex_schema as KospexSchema
import kospex_utils as KospexUtils
from kospex.habitat_config import HabitatConfig
from kospex.osi_queue import record_outcome
from kospex_query import KospexQuery

A = "github.com~acme~a"
B = "github.com~acme~b"
C = "gitlab.com~other~c"


def _git(repo_id):
    parts = KospexUtils.parse_repo_id(repo_id)
    return {"_repo_id": repo_id, "_git_server": parts["git_server"],
            "_git_owner": parts["org"], "_git_repo": parts["repo"]}


def dep(repo_id, path, ptype, name, version="1.0.0", **kw):
    return {**_git(repo_id), "hash": "h1", "file_path": path, "package_type": ptype,
            "package_name": name, "package_version": version, "resolved_version": version,
            "version_kind": "pinned", "version_operator": "", "package_use": "direct",
            "advisories": 0, "latest": 1, "last_checked": "2026-12-01 00:00:00",
            "resolution": "resolved", **kw}


def _file(repo_id, path, latest=1, file_hash="h1"):
    return {**_git(repo_id), "Provider": path, "hash": file_hash, "latest": latest,
            "tech_type": "|dependencies|"}


def build(tmp_path, monkeypatch):
    monkeypatch.setenv("KOSPEX_HOME", str(tmp_path))
    monkeypatch.delenv("KOSPEX_DB", raising=False)
    HabitatConfig.reset_instance()
    db = KospexSchema.connect_or_create_kospex_db()

    db[KospexSchema.TBL_REPOS].insert_all(
        [{**_git(r), "last_seen": "2026-12-01T00:00:00+00:00"} for r in (A, B, C)])
    db[KospexSchema.TBL_DEPENDENCY_DATA].insert_all([
        dep(A, "requirements.txt", "pypi", "typing_extensions"),
        dep(B, "requirements.txt", "pypi", "Typing.Extensions"),
        dep(A, "package.json", "npm", "react", "18.0.0"),
        dep(B, "package.json", "npm", "react-17", "npm:react@^17", version_kind="alias",
            resolved_version="17"),
        dep(A, "package.json", "npm", "requests"),
        dep(A, "requirements.txt", "pypi", "requests"),
        dep(A, "package.json", "npm", "lodash"),
        dep(A, "package.json", "npm", "lodash", "0.9.0", hash="h0", latest=0),
        dep(A, "saved-by-sca/package.json", "npm", "lodash"),
        dep(A, "gone/package.json", "npm", "lodash"),
        dep(A, "package.json", "npm", "express", "4.0.0"),
        dep(B, "package.json", "npm", "express", "^5.0.0", version_kind="caret",
            resolved_version="5.0.0", advisories=None),
        dep(C, "package.json", "npm", "express", "4.0.0"),
    ])
    db[KospexSchema.TBL_FILE_METADATA].insert_all([
        _file(A, "package.json"), _file(A, "requirements.txt"),
        _file(A, "gone/package.json", latest=0),
        _file(B, "package.json"), _file(B, "requirements.txt"),
        _file(C, "package.json"),
    ])
    record_outcome(db, A, {"package.json": "extracted"})
    return db


def query(tmp_path, monkeypatch):
    return KospexQuery(kospex_db=build(tmp_path, monkeypatch))
