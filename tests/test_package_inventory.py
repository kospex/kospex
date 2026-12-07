"""Package records, ecosystem totals, the top 20 and search: the rules behind the
package summary page."""
from kospex import package_summary as ps


def _r(**kw):
    row = {"_repo_id": "s~o~a", "file_path": "package.json", "package_type": "npm",
           "package_name": "left-pad", "package_version": "1.0.0",
           "resolved_version": "1.0.0", "version_kind": "pinned", "version_operator": "",
           "package_use": "direct"}
    return {**row, **kw}


def _lock(**kw):
    """A package-lock.json row: transitive."""
    return _r(file_path="package-lock.json", package_use="transitive", **kw)


def _totals(rows):
    return {t["ecosystem"]: t for t in ps.ecosystem_totals(ps.package_records(rows))}


def test_a_package_is_counted_once_across_spellings_and_aliases():
    rows = [_r(package_type="pypi", package_name="Typing_Extensions"),
            _r(package_type="pypi", package_name="typing-extensions", _repo_id="s~o~b"),
            _r(package_name="react", package_version="18.0.0", resolved_version="18.0.0"),
            _r(package_name="react-17", package_version="npm:react@^17",
               resolved_version="17", version_kind="alias")]
    totals = _totals(rows)
    assert (totals["pypi"]["packages"], totals["pypi"]["repos"]) == (1, 2)
    assert totals["npm"]["packages"] == 1


def test_first_party_rows_are_only_a_separate_figure():
    rows = [_r(package_name="app", version_kind="workspace", package_version="workspace:*",
               resolved_version="workspace:*"), _r()]
    totals = _totals(rows)["npm"]
    assert (totals["packages"], totals["first_party"]) == (1, 1)
    only_first_party = _totals(rows[:1])["npm"]
    assert (only_first_party["packages"], only_first_party["repos"],
            only_first_party["first_party"]) == (0, 0, 1)


def test_direct_only_transitive_and_not_stated_add_up_to_packages():
    rows = [_r(package_name="a", package_use="dev"),                      # direct (dev)
            _lock(package_name="b"),                                      # only transitive
            _r(package_name="c", file_path="yarn.lock", package_use="transitive"),  # not stated
            _lock(package_name="d"),                                      # direct elsewhere
            _r(package_name="d", _repo_id="s~o~b"),
            _lock(package_name="e"),                                      # transitive + not stated
            _r(package_name="e", file_path="yarn.lock", package_use="transitive")]
    t = _totals(rows)["npm"]
    assert (t["packages"], t["direct"], t["only_transitive"], t["not_stated"]) == (5, 2, 1, 2)
    assert t["direct"] + t["only_transitive"] + t["not_stated"] == t["packages"]


def test_a_package_direct_somewhere_is_not_only_transitive():
    t = _totals([_lock(), _r(_repo_id="s~o~b")])["npm"]
    assert (t["direct"], t["only_transitive"]) == (1, 0)


def test_no_transitive_rows_means_none_not_zero():
    t = _totals([_r(package_type="maven", file_path="pom.xml")])["maven"]
    assert t["transitive_uses"] is None
    assert t["transitive_repos"] == 0


def test_transitive_uses_and_the_repositories_that_have_them():
    rows = [_lock(package_name="a"), _lock(package_name="b"), _lock(package_name="a", _repo_id="s~o~b"),
            _r(package_name="a", _repo_id="s~o~c")]
    t = _totals(rows)["npm"]
    assert (t["transitive_uses"], t["transitive_repos"], t["repos"]) == (3, 2, 3)


def test_versions_total_sums_each_packages_distinct_versions():
    rows = [_r(), _r(package_version="^1.0.0", version_kind="caret", _repo_id="s~o~b"),
            _r(package_version="2.0.0", resolved_version="2.0.0", _repo_id="s~o~c"),
            _r(package_name="other", package_version="latest", resolved_version="latest",
               version_kind="latest")]
    t = _totals(rows)["npm"]
    assert (t["packages"], t["versions"]) == (2, 2)


def test_ecosystems_are_ordered_by_package_count():
    rows = [_r(package_type="go", file_path="go.mod", package_name="a"),
            _r(package_name="x"), _r(package_name="y")]
    assert [t["ecosystem"] for t in ps.ecosystem_totals(ps.package_records(rows))] == ["npm", "go"]


def _top(rows, ecosystem="npm", **kw):
    return ps.top_packages(ps.package_records(rows), ecosystem, **kw)


def test_top_packages_counts_direct_rows_by_default():
    rows = [_r(package_name="a"), _lock(package_name="a", _repo_id="s~o~b"),
            _lock(package_name="only-transitive")]
    top = _top(rows)
    assert top == [{"name": "a", "repos": 1, "versions": 1, "usages": 1}]


def test_top_packages_include_transitive_counts_every_row():
    rows = [_r(package_name="a"), _lock(package_name="a", _repo_id="s~o~b"),
            _lock(package_name="only-transitive")]
    top = {p["name"]: p for p in _top(rows, include_transitive=True)}
    assert top["a"]["repos"] == 2 and top["a"]["usages"] == 2
    assert "only-transitive" in top


def test_top_packages_sorts_by_repos_or_versions_with_ties_by_name_and_limits():
    rows = [_r(package_name="wide", _repo_id=f"s~o~{n}") for n in "abc"]
    rows += [_r(package_name=name, package_version=v, resolved_version=v)
             for name in ("beta", "alpha") for v in ("1.0.0", "2.0.0")]
    assert [p["name"] for p in _top(rows, by="repos")] == ["wide", "alpha", "beta"]
    assert [p["name"] for p in _top(rows, by="versions")] == ["alpha", "beta", "wide"]
    assert len(_top(rows, limit=2)) == 2


def test_top_packages_never_mixes_ecosystems():
    rows = [_r(package_name="a"), _r(package_type="go", file_path="go.mod", package_name="g")]
    assert [p["name"] for p in _top(rows, "go")] == ["g"]


def _search(rows, text, **kw):
    return ps.search_packages(ps.package_records(rows), text, **kw)


def test_search_matches_part_of_a_normalised_name_across_ecosystems():
    rows = [_r(package_type="pypi", package_name="Typing_Extensions", file_path="requirements.txt"),
            _r(package_name="typings"), _r(package_name="unrelated")]
    found, total = _search(rows, "TYPING")
    assert sorted((f["ecosystem"], f["name"]) for f in found) == [
        ("npm", "typings"), ("pypi", "Typing_Extensions")]
    assert total == 2
    assert _search(rows, "typing_ext")[1] == 1     # the spelling a person types


def test_search_reports_how_many_matched_when_it_limits():
    rows = [_r(package_name=f"pkg-{n}") for n in range(5)]
    found, total = _search(rows, "pkg", limit=2)
    assert (len(found), total) == (2, 5)


def test_search_counts_every_row_and_reports_repos_and_versions():
    rows = [_lock(package_name="a"), _r(package_name="a", _repo_id="s~o~b")]
    found, _ = _search(rows, "a")
    assert (found[0]["repos"], found[0]["versions"]) == (2, 1)


def test_search_with_no_match_or_no_text_is_empty():
    rows = [_r()]
    assert _search(rows, "zzz") == ([], 0)
    assert _search(rows, "   ") == ([], 0)
