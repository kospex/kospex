"""/dependencies/: the stale "Last checked" warning and the "not analysed" warning
each get a show/hide, matching /osi/."""
import re

import kweb2
import kospex_web as KospexWeb

REPO = "github.com~acme~app"
ROW = {"package_name": "a", "package_version": "1", "package_type": "pypi",
       "versions_behind": 0, "_repo_id": REPO, "file_path": "pyproject.toml"}


def _render(context):
    tmpl = kweb2.templates.get_template("dependencies.html")
    return tmpl.render({"request": None, "data": [ROW], **context})


def _text(fragment):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", fragment))


def _fresh(stale=True):
    return {"oldest": "2026-11-20 03:06:48", "newest": "2026-11-20 03:06:48",
            "never_checked": 0, "stale": stale, "max_age_days": 2, "cache_window": "1 day"}


def _stale_page(file_path=None, scope=REPO, repo_id=REPO):
    fix = KospexWeb.dependency_fix_commands(scope, repo_id, file_path)
    return _render({"freshness": _fresh(), "file_path": file_path, **fix})


def test_stale_page_for_a_file_offers_the_commands_for_that_file():
    html = _stale_page("pyproject.toml")
    line = html.split('id="last_checked"')[1].split("</p>")[0]
    assert ">show how to fix<" in line
    box = html.split('id="fix_stale"')[1]
    assert box.startswith(' class="hidden')
    text = _text(box.split("</div>")[0])
    assert "cd $KOSPEX_CODE/github.com/acme/app" in text
    assert "kospex sca -save pyproject.toml" in text
    assert f"krunner osi {REPO}" in text
    # The file's own command leads
    assert text.index("kospex sca -save pyproject.toml") < text.index("krunner osi")


def test_stale_repo_page_leads_with_krunner_and_a_placeholder_path():
    html = _stale_page()
    box = html.split('id="fix_stale"')[1].split("</div>")[0]
    assert "&lt;path to dependency file&gt;" in box
    text = _text(box)
    assert text.index(f"krunner osi {REPO}") < text.index("kospex sca -save")


def test_all_repositories_page_uses_osi_all():
    html = _stale_page(scope=None, repo_id=None)
    text = _text(html.split('id="fix_stale"')[1].split("</div>")[0])
    assert "krunner osi -all" in text and "$KOSPEX_CODE/SERVER/ORG/REPO" in text


def test_fresh_data_offers_no_fix():
    fix = KospexWeb.dependency_fix_commands(REPO, REPO, None)
    html = _render({"freshness": _fresh(stale=False), **fix})
    assert 'id="fix_stale"' not in html and "show how to fix" not in html


def test_rows_with_no_check_date_count_as_stale():
    freshness = KospexWeb.dependency_freshness([{"last_checked": None}])
    fix = KospexWeb.dependency_fix_commands(REPO, REPO, None)
    html = _render({"freshness": freshness, **fix})
    assert 'id="fix_stale"' in html


def test_file_path_in_the_fix_command_cannot_carry_shell_syntax():
    # CWE-77: file_path is a query parameter and the command is pasted into a shell
    for good in ("pyproject.toml", "packages/icons/package.json", "a@b/c+d.toml"):
        assert KospexWeb.dependency_fix_commands(REPO, REPO, good)["file_arg"] == good
    for bad in ("a;id", "$(id)", "`id`", "a b", "-rf", "x\ny", "a|b", "", None):
        assert KospexWeb.dependency_fix_commands(REPO, REPO, bad)["file_arg"] == \
            "<path to dependency file>", repr(bad)


def test_unsupported_is_a_count_with_explain_why_and_the_detail_hidden():
    files = [{"_repo_id": REPO, "Provider": p}
             for p in ("package.json", "a/build.sbt", "b/build.sbt")]
    html = _render({"unsupported": KospexWeb.unsupported_dependency_files(files),
                    "osi_url": f"/osi/{REPO}"})
    line = html.split('id="unsupported_files"')[1].split("</p>")[0]
    assert "2 files not analysed" in _text(line) and ">explain why<" in line
    assert "Open source inventory" not in line
    assert " of 3 dependency files" not in _text(html)
    detail = html.split('id="unsupported_detail"')[1].split("</div>")[0]
    assert detail.startswith(' class="hidden')
    assert "no parser for them yet" in _text(detail) and "build.sbt (2)" in _text(detail)
    assert f'href="/osi/{REPO}"' in detail


def test_the_not_analysed_line_ends_the_line():
    # inline-flex put "Last checked" on the same line as "explain why"
    files = [{"_repo_id": REPO, "Provider": "a/build.sbt"}]
    html = _render({"unsupported": KospexWeb.unsupported_dependency_files(files),
                    "freshness": _fresh()})
    tag = html.split('<p id="unsupported_files"')[1].split(">")[0]
    classes = re.search(r'class="([^"]*)"', tag).group(1).split()
    assert "flex" in classes and "inline-flex" not in classes
    last = html.split('<p id="last_checked"')[1].split(">")[0]
    assert "inline-flex" not in re.search(r'class="([^"]*)"', last).group(1).split()


def test_toggles_are_bound_by_one_script_before_the_table():
    html = _stale_page()
    script = html.index("querySelectorAll('[data-reveal]')")
    assert html.index('data-reveal="fix_stale"') < script < html.index('id="myTable"')


def test_no_toggles_when_there_is_nothing_to_explain():
    html = _render({"freshness": None, "unsupported": None})
    assert 'data-reveal="' not in html
