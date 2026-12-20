"""Graph page menu: "Add repos" and "Add key developers" return graph data.

Both go through GraphService, so a developer's repos and a repo's top authors
come out in the same {nodes, links} shape the page already merges.
"""
import sqlite_utils
import pytest

import kospex_schema as KospexSchema
from kospex_query import KospexQuery
from kweb_graph_service import GraphService

WHEN = "2024-01-01T00:00:00+00:00"


@pytest.fixture
def service():
    db = sqlite_utils.Database(memory=True)
    db.execute(KospexSchema.SQL_CREATE_COMMITS)
    n = 0
    # (repo, author, commits)
    plan = [
        ("github.com~acme~r1", "Ann@acme.com", 5),
        ("github.com~acme~r1", "bob@acme.com", 3),
        ("github.com~acme~r1", "cy@acme.com", 1),
        ("github.com~other~r2", "Ann@acme.com", 2),
    ]
    for repo, email, count in plan:
        server, owner, name = repo.split("~")
        for _ in range(count):
            n += 1
            db[KospexSchema.TBL_COMMITS].insert(
                {"_repo_id": repo, "hash": f"h{n}", "author_email": email,
                 "author_when": WHEN, "committer_when": WHEN,
                 "_git_server": server, "_git_owner": owner, "_git_repo": name},
                pk=["_repo_id", "hash"])
    kq = KospexQuery(kospex_db=db)

    class Service(GraphService):
        @property
        def query(self):
            return kq

    return Service()


def _ids(nodes, kind):
    return sorted(n["id"] for n in nodes if n["node_type"] == kind)


def test_author_repos_ignores_case_of_the_node_id(service):
    # A graph node id is lowercased, the stored email is not
    graph = service.get_author_repos_graph("ann@acme.com")
    assert _ids(graph["nodes"], "repo") == ["github.com~acme~r1", "github.com~other~r2"]
    assert _ids(graph["nodes"], "developer") == ["ann@acme.com"]
    assert {(l["target"], l["commits"]) for l in graph["links"]} == {
        ("github.com~acme~r1", 5), ("github.com~other~r2", 2)}


def test_author_repos_for_unknown_author_is_empty(service):
    assert service.get_author_repos_graph("nobody@acme.com") == {"nodes": [], "links": []}


def test_key_developers_are_the_top_by_commits(service):
    graph = service.get_key_developers_graph("github.com~acme~r1", top=2)
    assert _ids(graph["nodes"], "developer") == ["ann@acme.com", "bob@acme.com"]
    assert _ids(graph["nodes"], "repo") == ["github.com~acme~r1"]
    assert {l["commits"] for l in graph["links"]} == {5, 3}


def test_key_developers_default_returns_everyone_when_few(service):
    graph = service.get_key_developers_graph("github.com~acme~r1")
    assert len(_ids(graph["nodes"], "developer")) == 3


def test_key_developers_unknown_repo_is_empty(service):
    assert service.get_key_developers_graph("github.com~acme~nope") == {"nodes": [], "links": []}


def test_blank_ids_return_nothing_not_the_whole_database(service):
    # get_graph_info treats a falsy author or repo as "no filter"
    assert service.get_author_repos_graph("") == {"nodes": [], "links": []}
    assert service.get_key_developers_graph("") == {"nodes": [], "links": []}
