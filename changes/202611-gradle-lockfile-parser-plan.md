# Gradle Lockfile Parser Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Read `gradle.lockfile`, `buildscript-gradle.lockfile` and `settings-gradle.lockfile` into dependency rows with exact versions and `is_dev` from the configurations each entry is resolved in.

**Architecture:** A new pure extractor module `src/kospex/extractors/gradlelock.py`, reusing `gradle.py`'s `_template`, `_read_text` and `_TEST_CONFIGURATION`. Registered in `registry.py` for `sca` and `osi`, so both scan paths dispatch to it with no other wiring.

**Tech Stack:** Python 3.12, `re`, pytest.

**Spec:** `changes/202611-gradle-lockfile-parser.md`

## Global Constraints

- Run tests in the worktree via an in-process runner: `sys.path.insert(0, "<worktree>/src")`, `os.chdir("<worktree>")`, `pytest.main(...)`, run with `.venv/bin/python -I` (CLAUDE.md, "In a worktree").
- An unreadable file raises `kospex.extractors.errors.UnreadableManifest`; never returns `[]`.
- `requirements_type` is assigned as the string literal `"resolved"` (tests/test_requirements_type_mapping.py reads parser source).
- `ecosystem` `"gradle"`; `package_type` comes from the registry entry, `"maven"`.
- `declared_scope`: configurations comma-joined, sorted. `is_optional`, `runs_install_script`: `None`.
- No customer names, no session URLs, no private repo names in any artifact.
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **CRLF line endings** (a lockfile committed from Windows): entries parse identically; `\r` must not end up in a configuration name.
2. **A blank or whitespace-only line** (hand edit, merge resolution): skipped, not a raise.
3. **Git merge conflict markers** (`<<<<<<<`, `=======`, `>>>>>>>`) left in a committed lockfile: raise, since the file states two closures at once.
4. **An entry with a classifier or extra colon** (`g:a:1.0:jdk8=...`): raise, rather than mis-split the version.
5. **`empty=` with nothing after it**, and an entry repeated on two lines: the first is fine; a duplicate coordinate merges configurations rather than producing two rows.

Each has a test in Task 1.

---

### Task 1: The parser

**Files:**
- Create: `src/kospex/extractors/gradlelock.py`
- Test: `tests/test_extractors_gradlelock.py`

**Interfaces:**
- Consumes: `kospex.extractors.gradle._template() -> dict`, `_read_text(path) -> str` (raises `UnreadableManifest`; handles size cap, BOM, non-UTF-8), `_TEST_CONFIGURATION` (compiled regex).
- Produces: `extract_gradle_lockfile(path: str) -> list[dict]`; `is_production_configuration(name: str) -> bool`.

- [ ] **Step 1: Write the failing tests** in `tests/test_extractors_gradlelock.py`. Fixture helper `_lock(tmp_path, body, name="gradle.lockfile")` writes the three standard header comment lines plus `body`.

```python
def test_entry_fields(tmp_path):
    [r] = extract_gradle_lockfile(_lock(tmp_path,
        "com.cronutils:cron-utils:9.2.1=testRuntimeClasspath,mainPmdAuxClasspath\nempty=\n"))
    assert (r["package_name"], r["package_version"]) == ("com.cronutils:cron-utils", "9.2.1")
    assert r["ecosystem"] == "gradle" and r["requirements_type"] == "resolved"
    assert r["declared_scope"] == "mainPmdAuxClasspath,testRuntimeClasspath"
    assert r["is_optional"] is None and r["runs_install_script"] is None

@pytest.mark.parametrize("configs,is_dev", [
    ("runtimeClasspath", False),
    ("compileClasspath,runtimeClasspath", False),
    ("releaseRuntimeClasspath", False),
    ("productionRuntimeClasspath", False),
    ("compileClasspath", True),                    # compile-only, e.g. Lombok
    ("testRuntimeClasspath", True),
    ("debugUnitTestRuntimeClasspath", True),
    ("debugAndroidTestRuntimeClasspath", True),
    ("functionalTestRuntimeClasspath", True),
    ("testFixturesRuntimeClasspath", True),
    ("intellijPlatformRuntimeClasspath", True),
    ("intellijPlatformTestRuntimeClasspath_runLocalIde", True),
    ("checkstyle,pmd,spotbugs", True),
    ("dokkaHtmlRuntime", True),
    ("annotationProcessor", True),
    ("testRuntimeClasspath,runtimeClasspath", False),
])
def test_is_dev_from_configurations(tmp_path, configs, is_dev): ...

@pytest.mark.parametrize("name", ["buildscript-gradle.lockfile", "settings-gradle.lockfile"])
def test_build_classpath_lockfiles_are_all_dev(tmp_path, name):
    # runtimeClasspath here is the build's, not the application's
    ...  # every record is_dev True

def test_only_header_and_empty_returns_empty_list(tmp_path):
    assert extract_gradle_lockfile(_lock(tmp_path, "empty=incomingCatalogForLibs0\n")) == []

def test_crlf_line_endings(tmp_path): ...          # same record as LF; no "\r" in declared_scope
def test_blank_lines_are_skipped(tmp_path): ...
def test_duplicate_coordinate_merges_configurations(tmp_path): ...   # one row, union of configs

@pytest.mark.parametrize("bad", [
    "not a lockfile line\n",
    "g:a:1.0:jdk8=runtimeClasspath\n",
    "g:a=runtimeClasspath\n",
    "g:a:1.0=\n",
    "<<<<<<< HEAD\ng:a:1.0=runtimeClasspath\n=======\ng:a:1.1=runtimeClasspath\n>>>>>>> x\n",
    "empty=\nempty=\n",
])
def test_unreadable_lines_raise(tmp_path, bad):
    with pytest.raises(UnreadableManifest): ...

def test_directory_raises(tmp_path): ...
def test_non_utf8_raises(tmp_path): ...
def test_template_matches_get_package_template(): ...   # copy the pattern from test_extractors_yarn.py
```

- [ ] **Step 2: Run them to verify they fail**

Run: runner with `tests/test_extractors_gradlelock.py -q`
Expected: collection error, `ModuleNotFoundError: kospex.extractors.gradlelock`.

- [ ] **Step 3: Implement** `extract_gradle_lockfile(path)` and `is_production_configuration(name)` in `src/kospex/extractors/gradlelock.py`.

Production rule (spec, "The rule"): `name == "runtimeClasspath"`, or `name` ends with `RuntimeClasspath` (allow a `_suffix` after it, as IntelliJ's `..._runLocalIde`) with a non-empty prefix that does not match `_TEST_CONFIGURATION` and does not start with `intellijPlatform`. Basename `buildscript-gradle.lockfile` / `settings-gradle.lockfile` → every record `is_dev = True`. Entry line regex: one `group:artifact:version=configs` with no further `:` or whitespace in any part and a non-empty config list. Module docstring states the rule and the compile-only disagreement with `gradle.py`.

- [ ] **Step 4: Run the tests and verify they pass**

Run: runner with `tests/test_extractors_gradlelock.py -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add src/kospex/extractors/gradlelock.py tests/test_extractors_gradlelock.py
git commit -m "feat(extractors): read Gradle dependency lockfiles (#507)"
```

### Task 2: Register it, and measure on the five sample repos

**Files:**
- Modify: `src/kospex/extractors/registry.py:204-207` (the `gradle-lockfile` entry and its comment; move it into the parsed section beside the other Gradle entries)
- Modify: `tests/test_extractor_registry.py:43-44` (flip to `True`; add `("settings-gradle.lockfile", Kind.PACKAGE, True)`)
- Modify: `tests/test_assess_registry_dispatch.py` (add a `gradle.lockfile` fixture and a `("gradle.lockfile", "maven", [...])` row to `test_every_ecosystem_dispatches`)

**Interfaces:**
- Consumes: `extract_gradle_lockfile` from Task 1.
- Produces: registry entry `Extractor("gradle-lockfile", Kind.PACKAGE, _matcher(r"(buildscript-|settings-)?gradle\.lockfile"), ("sca", "osi"), "maven", "kospex.extractors.gradlelock:extract_gradle_lockfile")`, comment pointing at #507.

- [ ] **Step 1: Update the two test files** as listed above.
- [ ] **Step 2: Run them to verify they fail** (registry still says unsupported; dispatch returns nothing).
- [ ] **Step 3: Change the registry entry.**
- [ ] **Step 4: Run** `tests/test_extractor_registry.py tests/test_assess_registry_dispatch.py tests/test_extractor_unreadable_manifests.py tests/test_requirements_type_mapping.py -q`. Expected: pass, including the registry-wide directory contract.
- [ ] **Step 5: Measure** with a scratchpad script calling `extract_gradle_lockfile` on every `*gradle.lockfile` under the five repos in `~/code/github.com/` (`netflix/maestro`, `sonarsource/sonarlint-intellij`, `cmsgov/ab2d`, `linbit/linstor-server`, `posthog/posthog-android`). Expected: 58 files (57 plus sonarlint's `settings-gradle.lockfile`), 0 raise, about 7,494 rows less duplicates, and the production/dev split near 2,579 / 4,915 (the spec's survey used a cruder rule; report the actual figures and explain any gap).
- [ ] **Step 6: Commit**

```bash
git add src/kospex/extractors/registry.py tests/test_extractor_registry.py tests/test_assess_registry_dispatch.py
git commit -m "feat(extractors): register the Gradle lockfile parser for sca and osi (#507)"
```

### Task 3: Documentation, CHANGELOG, panopticas issue

**Files:**
- Modify: `docs/dependency-details.md` (new section after the `build.gradle` one, around line 1073; and the row for `gradle-lockfile` in the unparsed table around line 1300 is removed)
- Modify: `CHANGELOG.md` (`## Unreleased` → Added)

- [ ] **Step 1: `docs/dependency-details.md` section** `## gradle.lockfile, buildscript-gradle.lockfile, settings-gradle.lockfile`, with the same subsections as its neighbours: *Raises* (the Task 1 bad-line list, directory, non-UTF-8, over 1 MiB), *Returns `[]`* (only comments and `empty=`), *Quirks and decisions* (the production rule; the IntelliJ exception and why; compile-only disagreement with the build-file parser; build-classpath lockfiles all dev; duplicates merged; no direct/transitive; `settings-gradle.lockfile` needs panopticas to tag it), upstream link to Gradle's dependency-locking page, *Drift watch* (a new lockfile header or line shape; Gradle renaming runtime classpaths; the legacy `gradle/dependency-locks/` format, not read). Measured figures from Task 2 Step 5.
- [ ] **Step 2: CHANGELOG entry** under Unreleased → Added: one paragraph, what is read, the `is_dev` rule in one sentence, `(#507)`.
- [ ] **Step 3: File the panopticas issue** (`gh issue create --repo kospex/panopticas`): tag `settings-gradle.lockfile` as `gradle|dependencies|Maven` like the other two. Short; links kospex#507. Show the text to the user first.
- [ ] **Step 4: Full suite** with the runner (`-q -rs`), with a branch kweb on a free port per memory, and report passed / skipped counts.
- [ ] **Step 5: Commit**

```bash
git add docs/dependency-details.md CHANGELOG.md changes/202611-gradle-lockfile-parser-plan.md
git commit -m "docs: Gradle lockfile parser notes and CHANGELOG (#507)"
```
