# `/osi/` File Summary by Type Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The "Dependency File Summary" table on `/osi/` groups files by type (all `*.csproj` as one row) instead of by exact file name.

**Architecture:** A pure function in `src/kospex_web.py` groups the file rows the handler already has, using the registry entry `classify()` returns for each. The template renders one row per type with the file names inside an expandable `<details>`. No query or schema change.

**Amended after review:** the labels are a required `label` on each `Extractor` in
`src/kospex/extractors/registry.py`, and `dependency_file_types()` is in
`src/kospex/dependencies/file_types.py`, not in `src/kospex_web.py` as below.

**Tech Stack:** Python 3.12, FastAPI, Jinja2, DataTables, pytest.

**Spec:** `changes/202612-package-summary-pages.md`, "Pages" section 1. This is PR 1 of 4; the other three get their own plans.

## Global Constraints

- Work in a worktree; run tests with `PYTHONPATH=$PWD/src pytest`.
- No database migration, no new query, no new dependency.
- The "Individual Files" table does not change. *(Superseded by #577: above 500 files it is no longer rendered on `/osi/`; see `changes/202612-osi-paged-files.md`.)*
- File names are untrusted: rely on template autoescaping, never `|safe`.
- Every `REGISTRY` entry has a display label, enforced by a test.
- Scan config and lockfiles say "not a package source"; every other unparsed type, Dockerfile and runtime version files included, says "no" (the rule behind the "files not analysed" count, `_NOT_A_SOURCE_KINDS`). Files matching no entry form one "unrecognised" row. (Amended after review: the plan first said all non-package kinds.)
- No customer names, no commercial product names, no session URLs in any artifact or commit. Commits end with `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.

## Review Focus

- A scope with no dependency files: the page renders with an empty table (Task 2).
- The same type spelled with different case (`Cargo.toml`, `cargo.toml`): one type row, both names listed (Task 1).
- Many files of one name in one repository (a monorepo's `package.json`): every file counted, the repository once (Task 1).
- A file name containing markup: shown as text (Task 2).
- A row with no `Provider`: counted under "unrecognised", so the type rows still add up to the page's file count (Task 1).

---

### Task 1: Group files by type

**Files:**
- Modify: `src/kospex_web.py` (next to `_KIND_LABELS` and `osi_extraction_view`)
- Test: `tests/test_osi_file_types.py` (create)

**Interfaces:**
- Consumes: `classify(filename)` and `REGISTRY` from `kospex.extractors.registry`; `Kind.PACKAGE`. File rows are `file_metadata` dicts with `_repo_id` and `Provider` (the path in the repo).
- Produces:
  - `FILE_TYPE_LABELS: dict[str, str]`, keyed by `Extractor.name`
  - `dependency_file_types(files: list[dict]) -> list[dict]`, each:
    `{"label": str, "ecosystem": str | None, "files": int, "repos": int, "parsed": "yes" | "no" | "not a package source", "names": [{"name": str, "files": int, "repos": int}]}`

- [ ] **Step 1: Write the failing tests**

```python
"""Grouping of dependency files by type for /osi/."""
import kospex_web as KospexWeb
from kospex.extractors.registry import REGISTRY


def _f(path, repo="s~o~r"):
    return {"_repo_id": repo, "Provider": path}


def _by_label(files):
    return {row["label"]: row for row in KospexWeb.dependency_file_types(files)}


def test_every_registry_entry_has_a_label():
    assert set(KospexWeb.FILE_TYPE_LABELS) == {e.name for e in REGISTRY}


def test_csproj_files_form_one_type():
    row = _by_label([_f("src/App.csproj"), _f("src/Api.csproj", "s~o~r2"),
                     _f("t/App.csproj", "s~o~r2")])["*.csproj"]
    assert (row["ecosystem"], row["files"], row["repos"], row["parsed"]) == ("nuget", 3, 2, "yes")
    assert row["names"] == [{"name": "App.csproj", "files": 2, "repos": 2},
                            {"name": "Api.csproj", "files": 1, "repos": 1}]


def test_case_variants_share_a_type():
    row = _by_label([_f("a/Cargo.toml"), _f("b/cargo.toml")])["Cargo.toml"]
    assert row["files"] == 2 and row["repos"] == 1 and row["parsed"] == "no"
    assert sorted(n["name"] for n in row["names"]) == ["Cargo.toml", "cargo.toml"]


def test_monorepo_counts_every_file_and_the_repo_once():
    row = _by_label([_f(f"p{i}/package.json") for i in range(50)])["package.json"]
    assert (row["files"], row["repos"]) == (50, 1)


def test_non_package_kinds_are_not_a_package_source():
    rows = _by_label([_f("Dockerfile"), _f("go.sum"), _f(".github/dependabot.yml"), _f(".nvmrc")])
    assert {r["parsed"] for r in rows.values()} == {"not a package source"}
    assert {r["ecosystem"] for r in rows.values()} == {None}


def test_unmatched_and_missing_names_form_one_unrecognised_row():
    files = [_f("a/deps.weird"), _f("b/other.list"), {"_repo_id": "s~o~r"}, _f("package.json")]
    result = KospexWeb.dependency_file_types(files)
    assert _by_label(files)["Unrecognised files"]["files"] == 3
    assert sum(r["files"] for r in result) == len(files)


def test_sorted_by_files_then_label():
    files = [_f("go.mod"), _f("pom.xml"), _f("package.json"), _f("x/package.json")]
    assert [r["label"] for r in KospexWeb.dependency_file_types(files)] == \
        ["package.json", "go.mod", "pom.xml"]
```

- [ ] **Step 2: Run them to see them fail**

Run: `PYTHONPATH=$PWD/src pytest tests/test_osi_file_types.py -v`
Expected: FAIL, `module 'kospex_web' has no attribute 'FILE_TYPE_LABELS'`

- [ ] **Step 3: Implement `FILE_TYPE_LABELS` and `dependency_file_types()`**

Group on `classify(provider).extractor` (`None` is the unrecognised group); names are `os.path.basename(provider)`, `-` when there is no provider. `ecosystem` is `package_type` for `Kind.PACKAGE` entries only. `parsed` is `yes` when the entry has scanners; `not a package source` when its kind is in `_NOT_A_SOURCE_KINDS`; otherwise `no`. Sort types and names by (files descending, name).

Labels, exactly:

| Entry | Label | Entry | Label |
|---|---|---|---|
| pypi-requirements | requirements files | pipfile | Pipfile |
| pyproject | pyproject.toml | pipfile-lock | Pipfile.lock |
| npm-packagejson | package.json | poetry-lock | poetry.lock |
| pnpm-lock | pnpm-lock.yaml | pdm-lock | pdm.lock |
| npm-lock | package-lock.json | pylock | pylock.toml |
| npm-shrinkwrap | npm-shrinkwrap.json | mix-exs | mix.exs |
| go-mod | go.mod | mix-lock | mix.lock |
| nuget-csproj | *.csproj | pubspec | pubspec.yaml |
| uv-lock | uv.lock | pubspec-lock | pubspec.lock |
| yarn-lock | yarn.lock | bun-lock | bun.lock / bun.lockb |
| maven-pom | pom.xml | deno-lock | deno.lock |
| gradle-version-catalog | libs.versions.toml | nuget-fsproj-vbproj | *.fsproj / *.vbproj |
| gradle-build | build.gradle(.kts) | nuspec | *.nuspec |
| gradle-settings | settings.gradle(.kts) | nuget-central-versions | Directory.Packages.props |
| gradle-script | Other Gradle scripts | nuget-lock | packages.lock.json |
| gradle-lockfile | gradle.lockfile | dotnet-tools | dotnet-tools.json |
| sbt | *.sbt | paket | Paket files |
| mill | Mill build files | pnpm-workspace | pnpm-workspace.yaml |
| cargo-toml | Cargo.toml | python-version | .python-version |
| cargo-lock | Cargo.lock | nvmrc | .nvmrc |
| gemfile | Gemfile | ruby-version | .ruby-version |
| gemfile-lock | Gemfile.lock | dockerfile | Dockerfile |
| gemspec | *.gemspec | dependabot | dependabot.yml |
| composer-json | composer.json | renovate | Renovate config |
| composer-lock | composer.lock | go-sum | go.sum |
| | | yarn-pnp | Yarn PnP loaders |

- [ ] **Step 4: Run the tests**

Run: `PYTHONPATH=$PWD/src pytest tests/test_osi_file_types.py -v`
Expected: 7 passed

- [ ] **Step 5: Commit** `src/kospex_web.py` and the test: `feat: group dependency files by type for /osi/`

---

### Task 2: Show the grouped table on `/osi/`

**Files:**
- Modify: `src/kweb2.py:752-759` (the `osi` handler), `src/templates/osi.html` (the "Dependency File Summary" card and its `#dep_summary` DataTable options)
- Modify: `src/kospex_utils.py:1935` (delete `filenames_by_repo_id`; the handler is its only caller, confirm with `grep -rn filenames_by_repo_id src tests/*.py`)
- Modify: `CHANGELOG.md`
- Test: `tests/test_osi_template.py`

**Interfaces:**
- Consumes: `KospexWeb.dependency_file_types(files)` from Task 1.
- Produces: template context `file_types`, replacing `dep_files`.

- [ ] **Step 1: Write the failing tests**

In `tests/test_osi_template.py`, rename `"dep_files": []` to `"file_types": []` in `_render`, and add:

```python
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
```

- [ ] **Step 2: Run them to see them fail**

Run: `PYTHONPATH=$PWD/src pytest tests/test_osi_template.py -v`
Expected: the three new tests FAIL (no "File type" heading, no rows)

- [ ] **Step 3: Implement**

- Handler: `"file_types": KospexWeb.dependency_file_types(deps)`.
- Template columns, in order: File type, Ecosystem (`-` when none), # Files, # Repos, Parsed by kospex?.
- First cell: `data-order="{{ row.label }}"`, holding `<details><summary>label</summary>` and a list of `name — N files, M repos`, with a capped height and scrolling. DataTables search then also finds a row by a file name inside it. Native `<details>` needs no script.
- DataTables options for `#dep_summary`: `order: [[2, "desc"]]` stays, which is now # Files.
- `CHANGELOG.md`: add `## Unreleased` above `## 0.6.1`, with `### Changed`: "**`/osi/` Dependency File Summary groups files by type** (for example every `*.csproj` on one row), showing the ecosystem and whether kospex parses it. Expand a row for the file names."
- Delete `filenames_by_repo_id`.

- [ ] **Step 4: Run the whole suite with a branch kweb running**

Start the branch's kweb on a free port (check with `lsof`) and point the web tests at it, so `test_web_endpoints.py` runs against this branch and not `main` on :8000.

Run: `PYTHONPATH=$PWD/src pytest -rs`
Expected: 0 failed, and the web tests not skipped. Report the passed and skipped counts.

- [ ] **Step 5: Check the real page**

Open `/osi/` on the branch kweb. Expected: `*.csproj` is one row; `package.json` shows ecosystem `npm`; type file counts add up to the page's "dependency files found" number; expanding a row works after sorting and paging.

- [ ] **Step 6: Commit**: `feat: /osi/ file summary grouped by type`
