# Gradle lockfile parser (#507)

Status: implemented. The design below is as approved. Four things changed while building
it, and `docs/dependency-details.md` describes what shipped:

1. **`is_dev` is NULL for every row of a file that names no production runtime
   classpath.** The approved rule said dev for "everything else". 13 of maestro's 15
   lockfiles (1,328 rows) don't lock a runtime classpath, so it would have called their
   shipped libraries dev.
2. **`ecosystem` is `maven`, not `gradle`.** `gradle` would record every exact locked
   version as a minimum (`gte`).
3. **A file with neither entries nor `empty=` raises** (0 bytes, or cut off).
4. **57 files in total, not 58:** sonarlint-intellij has 9 `gradle.lockfile` plus the one
   `settings-gradle.lockfile`.

Review added: NULL also applies when only some production variants are locked, `empty=`
must be the last line (this replaces point 3), and control characters raise. After review, rule C was replaced on the dev side: dev needs
every configuration to be a known test, tool or compile-only one, and any other name is
NULL. sonarlint-intellij ships modules from `sqplugins` and `sloop`, which rule C called
dev. 111 of the 7,494 rows moved from dev to unknown; no production row changed.

## Intent

Read Gradle's dependency lockfiles so a repository that uses
[dependency locking](https://docs.gradle.org/current/userguide/dependency_locking.html)
gets its **exact resolved versions, transitive ones included**, not only the
versions its build files declare. Today the registry classifies `gradle.lockfile`
and `buildscript-gradle.lockfile` as `gradle-lockfile` with no parser, so they
report `unsupported`. `settings-gradle.lockfile` is not tagged by panopticas
0.0.24 and not matched by the registry, so kospex cannot see it at all.

## Goals

- A parser for `gradle.lockfile`, `buildscript-gradle.lockfile` and
  `settings-gradle.lockfile`, registered for `sca` and `osi`.
- `is_dev` filled from the configurations each entry is resolved in (rule below).
- The full configuration list kept in `declared_scope`, so the rule can be
  changed later from stored data without re-parsing.
- A section in `docs/dependency-details.md`.

## Non-goals

- The legacy per-configuration format, `gradle/dependency-locks/*.lockfile`.
  Not tagged by panopticas, and none in the five sample repositories.
- Linking a lockfile row to the same module's build-file row. Both are kept,
  as `package.json` and `package-lock.json` rows are today.
- Changing the build-file parser's `is_dev` rule.
- Direct vs transitive: the lockfile does not say, so it is not guessed.

## Anti-goals

- An unreadable lockfile returning `[]`. That reads as `empty`, "nothing to
  find" (see `docs/dependency-details.md`).
- `is_dev = False` asserted for an entry the file does not place on a
  production classpath.

## Format

```
# This is a Gradle generated file for dependency locking.
# Manual edits can break the build and are not advised.
# This file is expected to be part of source control.
com.cronutils:cron-utils:9.2.1=mainPmdAuxClasspath,testRuntimeClasspath
empty=spotbugsPlugins
```

`group:artifact:version=configuration[,configuration...]`, `#` comments, one
`empty=` line. Measured on the 57 lockfiles in the five sample repositories
(below): 7,494 entries, 117 distinct configurations, every non-comment line
matches that shape.

## Approaches considered for `is_dev`

`is_dev` (migration `0009`) means "not in the production closure". Nothing in
kospex reads it yet; it is stored for later queries such as "is this vulnerable
version only in tests".

- **A. Reuse the build-file rule** (`_is_dev_configuration`: test, androidTest,
  testFixtures, `classpath`). Consistent, but PMD, SpotBugs, Checkstyle, Dokka
  and compile-only entries would read as production.
- **B. A named list of tool configurations treated as dev**, in both parsers.
  More accurate, but a list to maintain, and it changes build-file rows.
- **C. Production means "on a runtime classpath"**. **Chosen.** A lockfile,
  unlike a build file, says exactly which classpaths resolve each module, and
  the runtime classpath is the production closure. No tool list.

### The rule

An entry is `is_dev = False` if any of its configurations is a **production
runtime classpath**, else `is_dev = True`:

- `runtimeClasspath`, or `<prefix>RuntimeClasspath` (Android variants such as
  `releaseRuntimeClasspath`, Spring Boot's `productionRuntimeClasspath`),
- **except** where the prefix is a test one by the build-file parser's
  `_TEST_CONFIGURATION` (`testRuntimeClasspath`, `debugUnitTestRuntimeClasspath`,
  `functionalTestRuntimeClasspath`, `testFixturesRuntimeClasspath`, ...),
- **and except** IntelliJ's `intellijPlatform*RuntimeClasspath`: those resolve
  the IDE a plugin runs inside, which the IDE provides, not the plugin. *(My
  call; the one name-based exception.)*

Everything else is dev: test classpaths, tool classpaths (PMD, SpotBugs,
Checkstyle, Dokka's `dokka*Runtime`, which are not `RuntimeClasspath`),
annotation processors, and compile-only (`compileClasspath` without
`runtimeClasspath`, e.g. Lombok).

**Deliberate disagreement with the build-file parser:** it counts `compileOnly`
as production, because a build file cannot see the classpath. Documented in
`docs/dependency-details.md`, not changed there.

`buildscript-gradle.lockfile` and `settings-gradle.lockfile` resolve the build's
own classpath, so every entry there is `is_dev = True`, as the build-file
parser treats `buildscript {}`.

## Record shape

- `package_name` `group:artifact`, `package_version` the version, `package_type`
  `maven`, `ecosystem` `gradle` (as the build-file parser).
- `requirements_type` `resolved` (as `yarn.lock` and `package-lock.json`).
- `declared_scope` the configurations, comma-joined, sorted.
- `is_optional`, `runs_install_script` `None`: the format does not say.

## Errors

- Raise `UnreadableManifest` for: a non-comment line that is neither an entry
  nor `empty=`; more than one `empty=` line; a file that is not UTF-8.
- `[]` is legitimate for a file with only comments and `empty=`
  (`SonarSource/sonarlint-intellij`'s `settings-gradle.lockfile` is one).

## Registry and panopticas

- Matcher becomes `(buildscript-|settings-)?gradle\.lockfile`, comment points
  at #507 not #229.
- `settings-gradle.lockfile` also needs panopticas to tag it `dependencies`,
  or `krunner osi` never offers it (osi reads only `|dependencies|`-tagged
  file_metadata). File a panopticas issue; the kospex side works once it lands.

## Test data

| repository | lockfiles |
|---|---|
| `Netflix/maestro` | 15 |
| `SonarSource/sonarlint-intellij` | 10 + `settings-gradle.lockfile` |
| `CMSgov/ab2d` | 20 |
| `LINBIT/linstor-server` | 1 |
| `PostHog/posthog-android` | 11 |

Unit tests use small hand-written fixtures. Before merge, every one of the 57
real lockfiles must parse with no `parse_error`, measured from the kospex DB
once the repos are fully synced.

## Left to the builder

Fixture layout, function names, and the exact regex for a coordinate line.
