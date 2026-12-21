# `kospex sca -dependabot`: enriching Dependabot alerts

Notes on **what `kospex sca -dependabot` adds to a Dependabot alerts file, what each
added field means, and when a field is empty**. Internal notes, like
[Dependency file details](dependency-details.md): not linked from other pages and not in
the sitemap.

## Purpose

`kgit github --dependabot` writes one JSONL line per open alert (see
[the queryables page](kgit-github-queryables.md)). Dependabot says an installed version is
vulnerable and names the first fixed version. It does not say:

- how far the installed version is from the **latest** release;
- how big the **minimum upgrade** (installed to patched) is;
- whether the **patched version itself** still carries advisories.

`kospex sca -dependabot` copies each line through unchanged and appends `sca_*` fields
that answer those three questions, using deps.dev. Nothing is written to the kospex
database.

## Usage

```bash
kospex sca -dependabot alerts.jsonl -out alerts-enriched.jsonl [-enrich] [-next-clean] [-overwrite]
```

- `-out` is required. The output is JSONL: same number of lines, same order, every input
  key unchanged, then every `sca_*` key (null when unknown). Every output line has the
  same keys.
- An existing file at `-out` is refused (a usage error, exit 2) unless `-overwrite` is
  given. The check is made before any lookups.
- Progress goes to stderr: `Enriching N alerts from FILE...` at the start, then
  `25 of N alerts enriched...` every 25 alerts, with a line of dots above it, one for each request made
  to deps.dev or OSV (terminal only; a lookup answered from the cache makes no dot). A
  summary of `sca_status` counts follows when the run finishes. Failed lookups are summarised on stderr too.
- Lookups are the point of the command, so there is no parse-only form. If lookups are
  off (`KOSPEX_DEPS_ENRICH=false`) and `-enrich` is not given, it exits 1 with:

  ```
  -dependabot looks alerts up on deps.dev, and lookups are off (KOSPEX_DEPS_ENRICH=false). Add -enrich to look it up anyway.
  ```

  `-enrich` overrides the setting for one run, the same rule and wording as `-package`.
  With lookups on, `-enrich` is harmless. `-no-enrich` is refused the same way as a
  disabled setting.
- Refused with `-dependabot` (a usage error): `-json`, `-scope`, `-save`, `-package`,
  `-repo` and a `FILE_PATH` argument. `-out` missing is also a usage error.

### Input keys the enricher reads

Only four keys of each input line are read:

| Key | Used for |
|---|---|
| `package_ecosystem` | GitHub's ecosystem name, mapped to a package type (below). Null or missing is `unsupported_ecosystem` |
| `package_name` | The package name. Must be a non-empty string |
| `current_version` | The installed version; empty or null means unknown. Must be a string or null |
| `patched_version` | The first fixed version; empty or null means no fix. Must be a string or null |

Other keys are copied through and ignored.

These are the names `kgit github --dependabot` writes (`ALERT_KEYS` in
`src/kospex/github_dependabot.py`); the enricher exposes the ones it reads as
`ALERT_KEYS_READ`, and a test checks they are all in `ALERT_KEYS`.

## Output fields

All fields are appended to every line. "Null" cases are listed per field; a row that
could not be enriched keeps its reason in `sca_status` and leaves the rest null.

### Outcome

| Field | Meaning |
|---|---|
| `sca_status` | `ok` or the reason the row is incomplete. See [Statuses](#statuses) |

Every `*_age_days` field is whole days from that version's publish date on deps.dev to the
day the command runs, so the same file gives larger numbers when re-run later. The three
ages describe three different versions: the installed one (`sca_current_age_days`), the first
fixed one (`sca_patched_age_days`) and the latest release (`sca_latest_age_days`).

### Current version to latest release (the `behind_*` fields)

The distance from the installed version to the **latest** release, using the same rule as
`versions_behind` elsewhere in kospex (pre-releases excluded). Null unless
`current_version` is known and the package was found. A **pre-release** installed version (`1.0.0-rc.1`) gives a null `sca_latest_version` and null `behind_*` fields while `sca_status` stays `ok`: release numbers alone would read it as the plain release.

| Field | Meaning |
|---|---|
| `sca_latest_version` | The latest release |
| `sca_latest_age_days` | Age of the latest release in days. Null with `sca_latest_version`, or when deps.dev lists that release without a publish date. Read from the release list, so it costs no extra request |
| `sca_behind_level` | `major`, `minor`, `patch` or `none`: the largest component that differs; `ahead` when the installed version is above the latest release (deps.dev's default can trail a release), in which case the counts are null |
| `sca_behind_major`, `sca_behind_minor`, `sca_behind_patch` | How far behind along the **upgrade path**, per component: the first release of each minor line plus the patches of the newest minor line of each major. Patches to a minor line that a newer minor superseded are not on the path, so these three do not add up to `sca_behind_releases` |
| `sca_behind_releases` | How many releases lie between the installed version and the **latest** release, counted by **version number, not by publish date**: every stable release deps.dev lists above the installed version, up to and including the latest. It includes patches to minor lines a newer minor superseded, and skips pre-releases. A backport published later but numbered below the installed version is not counted. To the first *fixed* version instead, see `sca_patched_releases` |
| `sca_current_age_days` | Age in days of the installed version (the alert's `current_version`, not the fix or the latest). Null when deps.dev has no publish date or that lookup failed; a failed lookup here does not change `sca_status` |

### Current version to patched version (the `sca_patched_diff_*` fields)

The size of the **minimum upgrade**: installed version to the first fixed version. The
`sca_patched_diff_*` fields are computed offline by `kospex.dependencies.version_diff` and
are null unless both `current_version` and `patched_version` are present and both parse as
versions. `sca_patched_releases` counts releases from deps.dev's release list instead.

| Field | Meaning |
|---|---|
| `sca_patched_diff_level` | `major`, `minor`, `patch`, `none` or `downgrade` |
| `sca_patched_diff_major`, `_minor`, `_patch` | The **raw per-component difference**, patched minus current |
| `sca_patched_releases` | How many releases lie between the installed version and the **patched** version, counted exactly as `sca_behind_releases` is (by version number, stable releases, above the installed version up to and including the patched one) but stopping at the first fixed version instead of the latest. Null when either version is a pre-release, when the patched version is below the installed one (`sca_patched_diff_level` is `downgrade`), when a version has no leading number, or when `current_version` or `patched_version` is missing. It does not need deps.dev to know the patched version, so a `not_found` row can still carry it |

**The raw-diff caveat.** The components are subtracted independently, so they can be
negative: `1.9.9` to `3.0.0` is major `2`, minor `-9`, patch `-9`. Read
`sca_patched_diff_level` for the direction and size class, and treat the three numbers as a
rough size, not a distance.

**`behind_*` and `sca_patched_diff_*` answer different questions.** `behind_*` is how far
the installed version is from the *latest* release (how stale). `sca_patched_diff_*` is how
big the *smallest fix* is (the least you must move to clear this alert). A package can be
three majors behind latest while the fix is a patch bump.

### Patched version still vulnerable

From deps.dev's advisories on the **patched** version, with GHSA and PYSEC aliases merged
into one entry each.

| Field | Meaning |
|---|---|
| `sca_patched_age_days` | Age in days of the patched version, the first fixed release (not the installed one or the latest). Null when there is no `patched_version`, deps.dev has no publish date for it, or the lookup failed or found no such version. Kept when only the advisory lookup failed, so a `lookup_error` row can still carry it |
| `sca_patched_version_vulnerabilities` | Count of **all** advisories deps.dev lists on `patched_version`. Nothing is subtracted: the patched version cannot contain the advisory it fixes, so any listed are other advisories |
| `sca_patched_version_max_cvss` | Highest CVSS 3 score among them. **Null when none is scored, never 0**: deps.dev sends `0` with no vector for an unscored advisory, and kospex treats that as unscored |
| `sca_patched_ghsa_ids` | The advisory ids, as a list. An empty list means none |

Null when `patched_version` is missing or its lookup failed. `0` / null / `[]` means
deps.dev knows the patched version and lists no advisories for it. These fields are set
when `patched_version` is present even if `current_version` is not.

### Next release with no known advisories (`-next-clean`)

Only with `-next-clean`: the four fields below are added to every row (null when not
attempted). Without the flag the output has none of them, so leaving it off is how you
avoid sending anything to `api.osv.dev`, for example where it is blocked.

For the alert's `current_version`, the first **stable, non-deprecated** release above it that
OSV lists no non-withdrawn advisory for, at any severity. The release list comes from deps.dev
and the advisories from OSV, the same definition as
[`kospex advisory-history`](kospex.md#advisory-history). "Clean" means OSV lists none: it is
not a claim the release is safe. It is looked up per package, not per alert: one OSV batch and
one cached fetch per advisory, whatever the number of alerts on that package. The package name
and versions are sent only after the private-package check passes.

| Field | Meaning |
|---|---|
| `sca_next_clean_version` | The release, spelled as deps.dev spells it (Go keeps its `v`). Null when the status is anything but `found` |
| `sca_next_clean_age_days` | Days since it was published; null when deps.dev lists it undated |
| `sca_next_clean_affected_between` | How many stable, non-deprecated releases with a known advisory lie between `current_version` and it. With `none`, all later ones. 0 with `current_has_no_osv_advisory`. Null with `lookup_error` |
| `sca_next_clean_status` | See below |

`sca_next_clean_status`: `found`; `found_below_patched` (the release is reported but lies below the
alert's own `patched_version`, so OSV and Dependabot disagree about the alert: read the version
as "OSV lists nothing here", not as a place to move to); `current_has_no_osv_advisory` (OSV lists
nothing for the installed version, although Dependabot raised an alert on it: a disagreement
between the sources, not "nothing to move to"); `none` (every later release is known to have an
advisory); `no_current_version`;
`current_is_prerelease` (as with `behind_*`, a pre-release is not placed among releases);
`not_in_release_list` (deps.dev does not list `current_version`); `lookup_error` (OSV did not
answer, or some later release's advisories could not be read and none of the readable ones is
clean, so `none` would claim more than was seen). Null when the row never reached a release list, which `sca_status` explains
(`private_skipped`, `unsupported_ecosystem`, `not_found`, `lookup_error`).

- **It never changes `sca_status`.** An OSV failure only sets `sca_next_clean_status`.
- **Unknown is never clean.** A release whose advisories could not all be read is skipped,
  not offered. So `found` means the version really has none, though a nearer one may be unknown.
- **A blocked OSV does not stall the run.** After 3 failed OSV batches in a row kospex stops
  asking OSV, prints one warning on stderr, and the remaining packages are `lookup_error`.
- **Ordering** is by version number (`_version_order_key`). Maven ordering uses the leading
  numbers only, so releases with the same numbers and different qualifiers are ordered as text.
- **It differs from `sca_patched_version_vulnerabilities`** on purpose: that count is deps.dev's
  advisories on the patched version. The two sources can disagree.
- **A summary** of the `sca_next_clean_status` counts goes to stderr with the `sca_status` ones.

## Statuses

`sca_status` is exactly one of:

| Status | When |
|---|---|
| `ok` | Both versions are present, the package was found and deps.dev knows the patched version |
| `no_current_version` | `current_version` is null or empty, typically a ranged requirement. `behind_*` and diff fields are null. The patched-version fields are still filled if `patched_version` is present |
| `no_patched_version` | `current_version` is known but `patched_version` is null: no fix exists. `behind_*` is filled; diff and patched-version fields are null |
| `private_skipped` | The package matches `KOSPEX_DEPS_PRIVATE` (or `GOPRIVATE` for Go). Nothing is sent to deps.dev |
| `unsupported_ecosystem` | The ecosystem is not one of the mapped ones |
| `not_found` | deps.dev **answered 404** for the package (or answered 200 with no versions), or answered 404 for the patched version. Only a 404 counts: it means "deps.dev has no such record". A patched version deps.dev does not know is `not_found`, not `ok` |
| `lookup_error` | Any other failed lookup: network error, TLS error, 5xx, rate limit. This includes a failed fetch of any one advisory record on the patched version (deps.dev answered the version but not an advisory): the three `sca_patched_version_*` / `sca_patched_ghsa_ids` fields are then null, never a partial count or a maximum over the advisories that did load. These are not cached, so a later alert for the same package retries |

If both `current_version` and `patched_version` are missing, `no_current_version` wins.
Rows are never dropped.

The order in which a row is checked is: ecosystem mapping, private-package check, package
lookup, then the version rules above. A failed package lookup therefore reports
`not_found` / `lookup_error` even when a version is also missing.

### Ecosystems

GitHub's names map as follows; anything else is `unsupported_ecosystem` (matched
case-insensitively).

| GitHub `package_ecosystem` | Package type |
|---|---|
| `pip` | `pypi` |
| `npm` | `npm` |
| `maven` | `maven` |
| `nuget` | `nuget` |
| `go` | `go` |
| `rubygems` | `rubygems` |
| `rust` | `cargo` |

`composer`, `actions`, `pub`, `swift`, `erlang`, `elm` and the rest are unsupported.

### Go versions

GitHub writes Go versions without the `v` (`0.17.0`), but deps.dev only knows the `v`
spelling (`v0.17.0`; the unprefixed form answers 404). For `go`, a version that starts
with a digit gets a leading `v` before the deps.dev lookups, for both `current_version`
and `patched_version`, and the latest release and the behind counts are measured against
deps.dev's own list, which also has the `v`. A version that already has the `v` is used
as is. `sca_latest_version` is therefore reported as deps.dev spells it (`v0.30.0`). The
input columns are never changed. Other ecosystems send versions unchanged.

### Private packages

Packages matching `KOSPEX_DEPS_PRIVATE` (comma-separated `ecosystem:prefix`, `maven` and
`go` only; `GOPRIVATE` is honoured for Go) are never looked up, whatever `-enrich` says,
and are written as `private_skipped`. An invalid `KOSPEX_DEPS_PRIVATE` is an error before
anything runs.

## Errors

- **A bad input line stops the run.** A line that is blank, not valid UTF-8, not valid
  JSON, JSON that is not an object, or an object whose `package_name` is missing, null,
  empty or not a string, or whose `current_version` / `patched_version` is neither a
  string nor null, is an error naming the **1-based line number**, and
  `-out` is **not written**: output goes to a temporary file that replaces `-out` only
  when every line is done, so a half-written file never looks complete and a previous
  result is kept. The message ends `<out> was not written.` Exit code 1.
- **Same file refused.** `-out` equal to the input (checked through symlinks and hard
  links) is refused before the input is opened or the output touched, even with
  `-overwrite`.
- **Unreadable input or unwritable output** (missing directory, no permission) is an error
  naming both paths, exit 1. `-out` is left as it was.

## Example

An alert as `kgit github --dependabot` writes it (see the
[queryables page](kgit-github-queryables.md)), enriched on 2026-11-24 with real deps.dev
lookups (abbreviated, `...` marks unchanged input keys):

```json
{"repo_id": "github.com~acme~payments", ..., "package_ecosystem": "npm", "package_name": "cookie", ..., "current_version": "0.4.0", "patched_version": "0.7.0", ..., "sca_status": "ok", "sca_latest_version": "2.0.2", "sca_latest_age_days": 17, "sca_behind_level": "major", "sca_behind_major": 2, "sca_behind_minor": 4, "sca_behind_patch": 5, "sca_behind_releases": 15, "sca_current_age_days": 2748, "sca_patched_diff_level": "minor", "sca_patched_diff_major": 0, "sca_patched_diff_minor": 3, "sca_patched_diff_patch": 0, "sca_patched_releases": 5, "sca_patched_age_days": 781, "sca_patched_version_vulnerabilities": 0, "sca_patched_version_max_cvss": null, "sca_patched_ghsa_ids": []}
```

Reading it: the installed `cookie` 0.4.0 is two majors behind the latest release (2.0.2)
and is about 7.5 years old. The fix is a small step (0.4.0 to 0.7.0, a `minor` change),
and deps.dev lists no advisories on 0.7.0. The latest-release figures and the minimum-fix
figures differ on purpose. These values come from deps.dev on that date and will change as
releases are published.

## Drift watch

What to check when upstream changes. Run a small alerts file with a known-good package
after any of these.

- **GitHub's alert shape.** The enricher reads four keys (`ALERT_KEYS_READ`), all written
  by `kgit github --dependabot`. Check the key names against `ALERT_KEYS` first, and
  whether GitHub has added ecosystems to Dependabot: a new one is `unsupported_ecosystem` until mapped in
  `ECOSYSTEM_MAP` in `src/kospex/dependabot_enrich.py`. Also check how GitHub spells the
  existing ones (`pip` / `rust` are GitHub's names, not deps.dev's).
- **`current_version` semantics.** The enricher trusts it as one exact version. If GitHub
  starts putting a range in it, the diff fields silently go null or wrong. (A `v` on a Go
  version is handled: see [Go versions](#go-versions).)
- **deps.dev status codes.** `not_found` relies on a 404 (or a 200 with no versions); any
  other status is `lookup_error`. If deps.dev starts answering a missing package with a
  different code, rows move from `not_found` to `lookup_error`. The same applies to how
  it answers a missing *version* of a known package.
- **deps.dev advisory scoring.** `cvss3Score: 0` with no vector means unscored and is
  reported as null. If deps.dev adds a CVSS 4 field or changes how unscored is sent,
  `sca_patched_version_max_cvss` may be wrong. Advisory ids come from `version_detail()`
  with GHSA / PYSEC aliases merged: if deps.dev changes its alias keys, counts can double.
- **Release ordering and pre-releases.** The latest release excludes pre-releases, as
  `kospex sca -package` does. A package that publishes only pre-releases reports odd
  `behind_*` values.
- **`KOSPEX_DEPS_PRIVATE` / `GOPRIVATE` rules** (`src/kospex/private_packages.py`): any
  change there changes which rows become `private_skipped`.
