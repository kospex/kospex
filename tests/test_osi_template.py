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


def _text(fragment):
    import re
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", fragment))


def test_unsupported_warning_is_a_count_with_explain_why_beside_it():
    import kospex_web as KospexWeb
    files = [{"_repo_id": "s~o~r", "Provider": p}
             for p in ("a/build.sbt", "b/build.sbt", "package.json")]
    _, commentary = KospexWeb.osi_extraction_view(files, extracted_keys=set())
    html = _render({"commentary": commentary, "file_number": 3,
                    "unsupported": KospexWeb.unsupported_dependency_files(files)})
    # Outside the collapsed #coverage_details block: the count and nothing else
    visible = html.split('id="coverage_details"')[0]
    line = visible.split('id="unsupported_files"')[1].split("</p>")[0]
    assert "2 files not analysed" in _text(line)
    # The toggle is on the same line as the count, not a paragraph of its own
    assert 'id="coverage_toggle"' in line and ">explain why<" in line
    assert "build.sbt" not in visible
    assert "no parser for them yet" not in visible
    assert " of 3 dependency files" not in _text(visible)
    # The rest of the sentence is inside the collapsed block, with the names
    details = _text(html.split('id="coverage_details"')[1])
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
    from kospex.dependencies.file_types import dependency_file_types
    return dependency_file_types(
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


def test_not_scanned_is_its_own_line_with_show_how_revealing_the_fix():
    commentary = {"no_parser": {"Package manifests": {"yarn.lock": 49}},
                  "not_a_source": {}, "not_scanned": 2042}
    html = _render({"commentary": commentary, "file_number": 5, "osi_cmd": "krunner osi s~o~r",
                    "repo_dir": "$KOSPEX_CODE/s/o/r"})
    line = html.split('id="not_scanned_line"')[1].split("</p>")[0]
    assert "2,042 supported files not yet scanned" in _text(line)
    assert 'id="fix_toggle"' in line and ">show how<" in line
    # The fix is collapsed behind it, and no longer inside "explain why"
    assert html.split('id="fix_details"')[1].startswith(' class="mt-2 hidden"')
    assert "To fix, run:" in html.split('id="fix_details"')[1]
    explain = html.split('id="coverage_details"')[1].split('id="not_scanned_line"')[0]
    assert "not yet scanned" not in explain and "To fix" not in explain
    # Bound before the file table, in plain JS, like the other toggle
    assert html.index('getElementById("fix_toggle")') < html.index('id="myTable"')


def test_not_scanned_line_absent_when_everything_is_scanned():
    html = _render({"file_number": 5})
    assert 'id="not_scanned_line"' not in html and 'id="fix_toggle"' not in html


def test_not_scanned_alone_has_no_empty_explain_why():
    commentary = {"no_parser": {}, "not_a_source": {}, "not_scanned": 7}
    html = _render({"commentary": commentary, "file_number": 7, "osi_cmd": "krunner osi -all",
                    "repo_dir": "$KOSPEX_CODE/SERVER/ORG/REPO"})
    assert 'id="coverage_toggle"' not in html and 'id="coverage_details"' not in html
    assert "7 supported files not yet scanned" in _text(html)


def _summary_row(label, ecosystem):
    return {"label": label, "ecosystem": ecosystem, "files": 3, "repos": 2,
            "parsed": "yes", "names": [{"name": label, "files": 3, "repos": 2}]}


def _row_after(html, label):
    """The rest of the Dependency File Summary row whose file type is `label`."""
    return html.split(f">{label}</summary>")[1].split("</tr>")[0]


def test_the_ecosystem_links_to_its_package_list():
    html = _render({"file_types": [_summary_row("pom.xml", "maven")]})
    cell = _row_after(html, "pom.xml")
    assert 'href="/dependencies/summary/?ecosystem=maven"' in cell
    assert ">maven</a>" in cell


def test_the_ecosystem_link_keeps_the_scope():
    html = _render({"id": "github.com~acme~app", "file_types": [_summary_row("pom.xml", "maven")]})
    assert 'href="/dependencies/summary/github.com~acme~app?ecosystem=maven"' in html


def test_a_file_type_with_no_ecosystem_has_no_link():
    html = _render({"file_types": [_summary_row("Dockerfile", None)]})
    cell = _row_after(html, "Dockerfile")
    assert "/dependencies/summary/" not in cell and ">-</td>" in cell


def test_every_ecosystem_a_file_type_names_is_one_the_list_accepts():
    from kospex.extractors.registry import REGISTRY, Kind

    named = {e.package_type for e in REGISTRY if e.kind == Kind.PACKAGE and e.package_type}
    assert named and named <= set(kweb2.package_types())


def test_files_not_listed_over_the_limit_keeps_summary_and_coverage():
    html = _render({"files_listed": False, "files_listed_max": 500, "file_number": 14000,
                    "file_types": [{"label": "package.json", "ecosystem": "npm", "files": 14000,
                                    "repos": 3000, "parsed": "yes", "names": []}]})
    assert 'id="files_not_listed"' in html
    assert "14000 dependency files are too many to list" in html
    assert 'id="myTable"' not in html
    # Everything above the files card is still there
    assert "Dependency File Summary" in html and "package.json" in html
    assert 'id="coverage_details"' in html


def test_files_listed_by_default_and_when_flagged():
    for context in ({}, {"files_listed": True}):
        html = _render(context)
        assert 'id="myTable"' in html and 'id="files_not_listed"' not in html


def _files_view(**over):
    rows = [{"_repo_id": "s~o~r", "_git_repo": "r", "Provider": "package.json",
             "committer_when": "2026-01-01", "status": "Active", "days_ago": 3, "extracted": True}]
    view = {"type": "package.json", "filename": None, "q": "", "sort": "days_ago", "order": "asc",
            "default_order": "asc",
            "paged": {"rows": rows, "page": 2, "pages": 3, "total": 250, "first": 101, "last": 101}}
    view.update(over)
    return view


def test_summary_links_each_type_and_name_to_its_files():
    html = _render({"id": "s~o~r", "file_types": [
        {"label": "package.json", "ecosystem": "npm", "files": 3, "repos": 2, "parsed": "yes",
         "names": [{"name": "package.json", "files": 3, "repos": 2}]}]})
    assert 'href="/osi/s~o~r?type=package.json"' in html
    assert 'href="/osi/s~o~r?type=package.json&amp;filename=package.json"' in html
    assert ">view files<" in html


def test_files_view_pages_sorts_and_filters_on_the_server():
    view = _files_view()
    html = _render({"id": "s~o~r", "files_view": view, "data": view["paged"]["rows"],
                    "files_listed": True, "file_number": 250})
    assert 'id="files_scope"' in html and "250 Files" in html
    assert "Individual Files for Type" in html and 'id="files_type"' in html
    assert 'id="filter_banner"' in html and "Showing dependencies for Type" in html
    assert 'id="all_types"' in html and "Show all files" in html and 'href="/osi/s~o~r"' in html
    # The ecosystem summary is not about this one type, so it is not on the page
    assert 'id="dep_summary"' not in html and "Dependency File Summary" not in html
    assert 'id="previous_page"' in html and 'id="next_page"' in html
    assert "page=1" not in html          # page 1 is the default and is dropped
    assert "page=3" in html
    assert 'id="sort_repo"' in html and 'id="download_csv"' in html and "download=true" in html
    assert 'name="q"' in html
    # The browser does not page a list the server already paged
    assert '$("#myTable").DataTable' not in html
    assert '$("#dep_summary").DataTable' not in html


def test_files_view_with_no_match_says_so():
    view = _files_view(paged={"rows": [], "page": 1, "pages": 1, "total": 0, "first": 0, "last": 0})
    html = _render({"id": None, "files_view": view, "data": [], "files_listed": True})
    assert 'id="no_matches"' in html and 'id="next_page"' not in html


def test_plain_page_still_uses_the_browser_table():
    html = _render({})
    assert '$("#myTable").DataTable' in html and 'id="files_scope"' not in html
    assert 'id="dep_summary"' in html and '$("#dep_summary").DataTable' in html
    assert "Individual Files for" not in html and 'id="filter_banner"' not in html
    assert 'id="sort_repo"' not in html


def test_filtered_view_says_the_fix_command_scans_only_that_type():
    view = _files_view()
    html = _render({"id": "s~o~r", "files_view": view, "data": view["paged"]["rows"],
                    "files_listed": True, "file_number": 250, "fix_type": "package.json",
                    "commentary": {"no_parser": {}, "not_a_source": {}, "not_scanned": 3},
                    "osi_cmd": "krunner osi s~o~r -type package.json",
                    "repo_dir": "$KOSPEX_CODE/s/o/r"})
    assert 'id="fix_scope_note"' in html and "scans only the files of type package.json" in html
    assert "krunner osi s~o~r -type package.json" in html
    # The command can be limited to a type now, so the old caveat must be gone.
    assert "cannot be limited" not in html and "#578" not in html
    plain = _render({"commentary": {"no_parser": {}, "not_a_source": {}, "not_scanned": 3},
                     "osi_cmd": "krunner osi -all", "repo_dir": "x"})
    assert 'id="not_scanned_line"' in plain and 'id="fix_scope_note"' not in plain


def test_a_filename_view_says_the_command_covers_the_whole_type():
    view = _files_view(type=None, filename="requirements-dev.txt")
    html = _render({"id": "s~o~r", "files_view": view, "data": view["paged"]["rows"],
                    "files_listed": True, "file_number": 250, "fix_type": "requirements files",
                    "commentary": {"no_parser": {}, "not_a_source": {}, "not_scanned": 3},
                    "osi_cmd": "krunner osi s~o~r -type 'requirements files'",
                    "repo_dir": "$KOSPEX_CODE/s/o/r"})
    assert "scans every file of type requirements files" in html
    assert "not only those named requirements-dev.txt" in html


def test_fix_commands_add_a_quoted_type():
    import kospex_web as KospexWeb
    assert KospexWeb.osi_fix_commands(None, file_type="go.mod")["osi_cmd"] == \
        "krunner osi -all -type go.mod"
    assert KospexWeb.osi_fix_commands("github.com~androidx", file_type="requirements files")[
        "osi_cmd"] == "krunner osi github.com~androidx -type 'requirements files'"
    assert KospexWeb.osi_fix_commands("s~o~r", "s~o~r", file_type="*.csproj")["osi_cmd"] == \
        "krunner osi s~o~r -type '*.csproj'"
    assert KospexWeb.osi_fix_commands("s~o~r", file_type="build.gradle(.kts)")["osi_cmd"] == \
        "krunner osi s~o~r -type 'build.gradle(.kts)'"


def test_fix_type_is_only_ever_a_label_kospex_knows():
    # CWE-77: type and filename come from the query string and the result is pasted
    # into a shell, so anything that is not a known label gives no type at all.
    import kospex_web as KospexWeb
    assert KospexWeb.osi_fix_type("go.mod", None) == "go.mod"
    assert KospexWeb.osi_fix_type(None, "go.mod") == "go.mod"
    assert KospexWeb.osi_fix_type(None, "requirements-dev.txt") == "requirements files"
    assert KospexWeb.osi_fix_type(None, None) is None
    for bad in ("$(id)", "go.mod; id", "`id`", "go.mdo"):
        assert KospexWeb.osi_fix_type(bad, None) is None, bad
    # A name no extractor claims is the catch-all type, which is not scannable.
    assert KospexWeb.osi_fix_type(None, "notes.txt") is None
