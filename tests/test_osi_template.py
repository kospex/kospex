"""Render tests for the /osi/ page (sub-project B)."""
import kweb2


def _render(context):
    tmpl = kweb2.templates.get_template("osi.html")
    base = {"request": None, "data": [], "file_number": 0,
            "file_types": [], "status": {},
            "commentary": {"no_parser": {}, "not_a_source": {}, "not_scanned": 0},
            "status_days": {"active": 90, "aging": 180, "stale": 365}}
    base.update(context)
    return tmpl.render(base)


def test_extracted_badges_and_commentary():
    rows = [
        {"_repo_id": "s~o~r", "_git_repo": "r", "Provider": "requirements.txt",
         "committer_when": "2025-01-01", "status": "Active", "days_ago": 1, "extracted": True},
        {"_repo_id": "s~o~r", "_git_repo": "r", "Provider": "yarn.lock",
         "committer_when": "2025-01-01", "status": "Active", "days_ago": 1, "extracted": False},
    ]
    commentary = {"no_parser": {"Package manifests": {"yarn.lock": 49}},
                  "not_a_source": {"SCA config": {"dependabot.yml": 40}},
                  "not_scanned": 5}
    html = _render({"data": rows, "file_number": 2, "commentary": commentary})
    assert "Extracted?" in html
    assert "Yes" in html and "No" in html
    assert "Package manifests" in html and "yarn.lock" in html and "49" in html
    assert "Recognised, but not scanned for packages" in html and "SCA config" in html
    assert "not yet scanned" in html.lower()


def test_extracted_file_links_to_its_dependencies():
    rows = [
        {"_repo_id": "s~o~r", "_git_repo": "r", "Provider": "docs/requirements.txt",
         "committer_when": "2025-01-01", "extracted": True},
        {"_repo_id": "s~o~r", "_git_repo": "r", "Provider": "yarn.lock",
         "committer_when": "2025-01-01", "extracted": False},
    ]
    html = _render({"data": rows, "file_number": 2})
    assert 'href="/dependencies/s~o~r?file_path=docs/requirements.txt"' in html
    # Nothing extracted => no dependencies to show, so no link
    assert "file_path=yarn.lock" not in html


def test_all_extracted_message():
    html = _render({"commentary": {"no_parser": {}, "not_a_source": {}, "not_scanned": 0}})
    assert "all discovered dependency files have extracted details" in html.lower()


def test_coverage_lives_in_dependency_files_card_behind_toggle():
    html = _render({"file_number": 3})
    assert "Dependency Files and Coverage" in html
    assert "Dependency extraction coverage" not in html
    # Coverage detail is collapsed by default, revealed by the show/hide link
    assert 'id="coverage_details" class="mt-4 hidden"' in html
    assert 'id="coverage_toggle"' in html and 'aria-expanded="false"' in html
    assert ">show details<" in html
    # Count line comes before the collapsed details
    assert html.index("3 dependency files found") < html.index('id="coverage_details"')


def test_coverage_toggle_is_wired_before_the_file_table():
    # On the all-repos page the Individual Files table is ~33 MB, and jQuery
    # loads after it, so a handler bound in $(document).ready left the link
    # dead for seconds after it was on screen. The binding must sit right
    # after the toggle, in plain JS, ahead of the table.
    html = _render({"file_number": 3})
    bind = html.index('getElementById("coverage_toggle")')
    assert html.index('id="coverage_toggle"') < bind < html.index('id="myTable"')
    assert '$("#coverage_toggle")' not in html


def test_unsupported_warning_is_a_count_with_the_detail_behind_explain_why():
    import re
    import kospex_web as KospexWeb
    files = [{"_repo_id": "s~o~r", "Provider": p}
             for p in ("a/build.sbt", "b/build.sbt", "package.json")]
    _, commentary = KospexWeb.osi_extraction_view(files, extracted_keys=set())
    html = _render({"commentary": commentary, "file_number": 3,
                    "unsupported": KospexWeb.unsupported_dependency_files(files)})
    text = lambda h: re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", h))
    # Outside the collapsed #coverage_details block: the count and nothing else
    visible = html.split('id="coverage_details"')[0]
    assert 'id="unsupported_files"' in visible
    assert "2 files not analysed" in text(visible)
    assert "build.sbt" not in visible
    assert "no parser for them yet" not in visible
    assert " of 3 dependency files" not in text(visible)
    assert ">explain why<" in html
    # The toggle sits under the warning it explains
    assert html.index('id="unsupported_files"') < html.index('id="coverage_toggle"')
    # The rest of the sentence is inside the collapsed block, with the names
    details = text(html.split('id="coverage_details"')[1])
    assert "kospex has no parser for them yet, so their packages are not shown:" in details
    assert "build.sbt (2)" in details


def test_unsupported_count_is_singular_for_one_file():
    import re
    import kospex_web as KospexWeb
    files = [{"_repo_id": "s~o~r", "Provider": "build.sbt"}]
    html = _render({"file_number": 1,
                    "unsupported": KospexWeb.unsupported_dependency_files(files)})
    visible = re.sub(r"<[^>]+>", "", html.split('id="coverage_details"')[0])
    assert "1 file not analysed" in visible


def test_column_descriptions_match_development_status_bands():
    import re
    import kospex_utils as KospexUtils
    days = {"active": KospexUtils.DEV_STATUS_ACTIVE_DAYS,
            "aging": KospexUtils.DEV_STATUS_AGING_DAYS,
            "stale": KospexUtils.DEV_STATUS_STALE_DAYS}
    html = _render({"status_days": days})
    details = html.split('id="column_details"')[1].split("</dl>")[0]
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", details))

    # Each band's stated edges give the status development_status() returns there
    edges = {"Active": (0, days["active"]),
             "Aging": (days["active"] + 1, days["aging"]),
             "Stale": (days["aging"] + 1, days["stale"])}
    for status, (low, high) in edges.items():
        assert KospexUtils.development_status(low) == status
        assert KospexUtils.development_status(high) == status
    assert KospexUtils.development_status(days["stale"] + 1) == "Unmaintained"

    assert f"Active - modified in the last {days['active']} days" in text
    assert f"Aging - last modified {days['active'] + 1} to {days['aging']} days ago" in text
    assert f"Stale - last modified {days['aging'] + 1} to {days['stale']} days ago" in text
    assert f"Unmaintained - not modified for more than {days['stale']} days" in text
    assert "Extracted? - kospex has parsed and enriched" in text
    # Moved into the descriptions, not left under the table as well
    assert html.count("has parsed and enriched dependency details") == 1


def test_fix_commands_fill_in_a_repo_and_use_placeholders_otherwise():
    import kospex_web as KospexWeb
    repo = "github.com~androidx~androidx"
    assert KospexWeb.osi_fix_commands(repo, repo) == {
        "osi_cmd": f"krunner osi {repo}",
        "repo_dir": "$KOSPEX_CODE/github.com/androidx/androidx"}
    nested = "gitlab.com~group~~sub~repo"
    assert KospexWeb.osi_fix_commands(nested, nested)["repo_dir"] == \
        "$KOSPEX_CODE/gitlab.com/group/sub/repo"
    assert KospexWeb.osi_fix_commands("github.com~androidx") == {
        "osi_cmd": "krunner osi github.com~androidx",
        "repo_dir": "$KOSPEX_CODE/SERVER/ORG/REPO"}
    assert KospexWeb.osi_fix_commands(None)["osi_cmd"] == "krunner osi -all"


def test_fix_commands_keep_shell_syntax_out():
    # CWE-77: the id comes from the request path and the commands are pasted into a shell
    import kospex_web as KospexWeb
    for bad in ("github.com~x$(id)~y", "github.com~x;id~y", "x`id`"):
        fix = KospexWeb.osi_fix_commands(bad, bad)
        assert fix == {"osi_cmd": "krunner osi <scope>",
                       "repo_dir": "$KOSPEX_CODE/SERVER/ORG/REPO"}, bad


def test_not_scanned_fix_lists_both_commands():
    commentary = {"no_parser": {}, "not_a_source": {}, "not_scanned": 5}
    html = _render({"commentary": commentary, "file_number": 5, "osi_cmd": "krunner osi s~o~r",
                    "repo_dir": "$KOSPEX_CODE/s/o/r"})
    assert "To fix, run:" in html
    fix = html.split('id="not_scanned_fix"')[1].split("</pre>")[0]
    lines = [line.strip() for line in fix.split(">", 1)[1].splitlines()]
    assert lines == [
        "krunner osi s~o~r    # sync all supported dependencies",
        "or",
        "cd $KOSPEX_CODE/s/o/r",
        "kospex sca -save &lt;path to dependency file&gt;    # sync a single file",
    ]


def test_toggle_says_show_details_when_nothing_to_explain():
    html = _render({"file_number": 1, "unsupported": None})
    assert ">show details<" in html
    assert 'id="unsupported_files"' not in html


def _types(*paths):
    import kospex_web as KospexWeb
    return KospexWeb.dependency_file_types(
        [{"_repo_id": "s~o~r", "Provider": p} for p in paths])


def _summary_table(html):
    return html.split('id="dep_summary"')[1].split("</table>")[0]


def test_file_summary_is_one_row_per_type_with_names_inside():
    table = _summary_table(_render({"file_types": _types("a/App.csproj", "b/Api.csproj")}))
    body = table.split("<tbody")[1]
    assert body.count("<tr") == 1
    for heading in ("File type", "Ecosystem", "# Files", "# Repos", "Parsed by kospex?"):
        assert heading in table
    assert "<details" in body and "*.csproj" in body
    assert "App.csproj" in body and "Api.csproj" in body
    assert "nuget" in body


def test_file_summary_empty_scope_renders():
    table = _summary_table(_render({"file_types": []}))
    assert "<tr" not in table.split("<tbody")[1]


def test_file_names_are_escaped():
    html = _render({"file_types": _types("x/<img src=x>.csproj")})
    assert "<img src=x>" not in html
    assert "&lt;img src=x&gt;.csproj" in html
