# Package summary, exposure drill-down and `/osi/` file grouping

Status: design, not built.

## Intent

`dependency_data` already records what every synced repository consumes, but kweb
only lists it row by row. Three readers need it summarised:

| Reader | Question |
|---|---|
| Development manager, head of engineering | Where has version sprawl built up? |
| Security operations, incident response, then the development manager doing the remediation | Who is exposed to a problem with this package? |
| Anyone describing the estate | What is it built from, and how much of it did we choose? |

## Goals

- High-level numbers: packages per ecosystem and in total, direct and transitive.
- Per package: usages, versions in use, and the number of repositories using it.
- From a package name, every repository and file that has it.
- `/osi/` summarises dependency files by type, not by exact file name.

## Non-goals

- Suggesting who should fix or who to contact.
- Answering "who is affected by this CVE": only an advisory count is stored, not the
  advisory ids.
- Risk scoring or ranking.
- Trends over time.
- A JSON API.
- Developer (author email) scope. It is refused with 400, as `/dependencies/` does.

## Anti-goals

These make the feature a failure even if it works:

- Absence reading as "not exposed" when some dependency files were never read.
- A range's lowest version reading as the installed version.
- First-party workspace packages counted as open source consumption.
- "Not recorded" (no transitive data) shown as 0.

## Constraints

- No database migration.
- SQL must run on SQLite 3.26. Aggregate `FILTER (WHERE ...)` (3.30) is not available
  and the test guard does not catch syntax: use `SUM(CASE ...)`.
- Scopes are all, server, org and repo, through `get_id_params`,
  `_require_known_scope` (404) and `KospexQuery._apply_request_scope`.
- Only `latest = 1` rows. Only the synced HEAD of each repository is covered.
- `latest = 1` does not mean the file still exists: rows from deleted files keep it
  (1,714 rows from 7 files in the sample database, #290). See "Deleted files" below.
- Package names, versions and file paths come from repositories and are untrusted:
  template autoescaping, `urlencode` in links, `krunner_utils.spreadsheet_safe` on
  every CSV cell (CWE-1236), and no raw package name in a `Content-Disposition`
  header.

## Approaches

| | Approach | For | Against |
|---|---|---|---|
| **A (chosen)** | Aggregate when the page loads; server-rendered pages; paging, sort and search in the query string | No migration, never stale, links are shareable | Slows as the estate grows; a reload per sort or page |
| B | A precomputed summary table filled by `krunner osi` / `kospex rebuild` | Fast at any size; could later hold history | Migration; can go stale; distinct counts don't add up across repos, so each scope needs its own rows |
| C | A JSON API with DataTables server-side processing | Smoother; scriptable | Most code and testing; no current page works this way |

A was chosen because speed is not yet a problem: grouping all 20,190 package names of
a 100,000-row database took 0.12s as a direct query. The queries written for A are
what B would use to fill its table.

## Counting rules

All pages share these. They belong in one pure module,
`src/kospex/package_summary.py`.

- **Ecosystem** is `package_type`. Gradle dependencies are `maven`.
- **Deleted files** *(call)*: leave out rows whose file has `file_metadata` records
  but no `latest = 1` one. Keep rows whose file has no record at all (for example,
  saved with `kospex sca -save`). `/dependencies/` is not changed here; fixing the
  stored rows is #290.
- **npm aliases** *(call)*: a row with `version_kind = 'alias'` counts as the target
  package (`npm_alias_target()`), not the alias name, and the drill-down shows the
  name it was written as. The alias name is not a package of its own.
- **Known limit, npm aliases in lockfiles:** lockfile rows record the alias name and
  not the target, so an aliased install is listed under the alias. The package page
  says so. Fixing it needs the lockfile extractors to record the target.
- **A bound is not a version** (added after review): where the recorded version is
  only a ceiling or an exclusion in the declaration (`<7`, `!=2.0`), it counts as no
  version and its advisory count as unknown.
- **Search by name** (added after use): `?name=` with no ecosystem lists the ecosystems in
  scope that have a package of that name, each linking to its page. A package not found
  for an ecosystem offers this search. No CSV until an ecosystem is chosen.
- **Package** is (ecosystem, name). The same name in two ecosystems is two packages.
  *Builder-level call:* PyPI names are matched under PEP 503 normalisation and NuGet
  names ignoring case, for both grouping and search.
- **First-party detection is approximate.** Only `workspace` and `link` references
  are recognised. A repository's own packages referenced by an ordinary version or
  `*`, and internal Maven or Go modules, are still counted, because the names each
  repository publishes are not recorded. The summary and list pages say the count
  "may include some of your own". Detecting them properly needs a schema change and
  is separate work; also excluding `KOSPEX_DEPS_PRIVATE` matches was considered and
  not taken (it covers only Maven and Go).
- **First-party references:** rows whose `version_kind` is `workspace` or `link` are
  left out of every package, version and usage count, and reported as one separate
  figure. In the sample database 7,692 of 17,713 npm names appear only this way,
  mostly one monorepo's packages referring to themselves.
- **Usage** is one `dependency_data` row: one entry in one file of one repository.
- **Versions in use** counts distinct versions with the range operator removed, so
  `^3.7.7` and `3.7.7` are one. A row with no concrete version (`latest`, `catalog:`,
  blank and the like) adds no version, but still counts as a usage and a repository.
  Use `resolved_version` where it holds a concrete version. It is empty on rows saved
  with lookups off (`not_checked`, `private_skipped`): derive the version from
  `package_version` for those, so they don't count as having none.
- **Use** *(call)* has three states. `yarn.lock` and Gradle lockfile rows are all
  saved as `transitive` although neither format says which are direct, so they are
  **not stated**. Otherwise `transitive` is transitive, and anything else (`dev`,
  `peer`, `optional`, NULL) is **direct**. Not stated rows count towards totals but
  not the direct-only view. A package is "only transitive" when it has transitive
  rows and no direct or not stated row, and a "transitive use" is a transitive row.
- **Not stated only:** packages with neither a direct nor a transitive row are
  counted in their own figure, so the columns add up.
- **Transitive recorded:** an ecosystem with no transitive rows in the scope shows
  "not recorded", not 0.
- **Known from** *(call)*, per row, first match: `lockfile` (the file is a lockfile);
  `exact pin` (`version_kind = 'pinned'`); `exact commit` (`commit`);
  `declared version` (a `go.mod` requirement or a bare Maven version, which are
  minimums or preferences that the build may override); `range (lowest)`; or
  `not stated`.
- **Files not read** *(call)*: the warning counts files with a `parse_error` outcome,
  files never examined, and files with no parser. A file that was read and declares
  nothing (`empty`) is not counted. This comes from the per-repository
  `OSI_EXTRACTION` outcomes (`kospex.osi_queue.get_outcome()`), not from "has no
  rows", which in the sample database is mostly `empty` files.

## Pages

### 1. `/osi/` and `/osi/{scope}`: file summary by type

The "Dependency File Summary" table groups by the registry entry that
`classify()` returns for each file.

```
File type         Ecosystem  Files   Repos  Parsed by kospex?
package.json      npm        11,522    165  yes
build.gradle      maven       1,550     24  yes
*.csproj          nuget          15      5  yes
Cargo.toml        cargo          44     11  no
```

- Each row expands to the file names inside it, with their file and repo counts.
- Every registry entry has a display label, enforced by a test over `REGISTRY`.
- Scan config and lockfiles (`dependabot.yml`, `go.sum`) say "not a package source".
  Everything else kospex doesn't parse, Dockerfile and the runtime version files
  included, says "no": the table follows the rule behind the "files not analysed"
  count (`_NOT_A_SOURCE_KINDS`), so the two never disagree. Files matching no entry
  form one "unrecognised" row.
- The "Individual Files" table does not change. *(Superseded by #577: see `changes/202612-osi-paged-files.md`.)*

### 2. `/dependencies/package/{scope}?ecosystem=npm&name=handlebars`

The all-repositories form has no `{scope}`. The name is a query parameter because it
can contain `/` and `:`.

```
npm / handlebars            Scope: All repositories
19 repos · 10 versions · 33 usages        [ Download CSV ]
! Some dependency files here couldn't be read. Not listed does not mean not exposed.

Version  Repos  Advisories
4.7.9    ...        3
4.7.7    ...       11

Repo       Version  Known from      Use         Advisories  Repo activity  File
bluebird   4.1.2    lockfile        transitive  19          ...            package-lock.json
blueprint  ^4.7.9   range (lowest)  dev         3           ...            packages/icons/package.json
```

- Shows every row, transitive included.
- The version table comes first and filters the repository table (`&version=`). With a
  version selected, the version table shows only that version.
- **Repo activity** is `development_status()` of the repository's last commit.
- **File** links to `/dependencies/{repo_id}?file_path=`.
- Advisory counts are as of the last check; show the page's "Last checked" freshness
  (`dependency_freshness`) and the "files not read" warning. State that only the
  current branch is covered.
- A NULL advisory count is shown as unknown, never 0.
- First-party references are listed, labelled as such, and left out of the counts.
- A name with no rows is a 200 page saying it was not found in this scope, with the
  same warnings. A missing or unknown `ecosystem` is a 400.
- `&download=true` gives the repository table as CSV.
- Package names on `/dependencies/` link here.

### 3. `/dependencies/summary/{scope}`

```
Your estate consumes 12,498 packages
(about 28,000 package versions). May include some of your own.

Ecosystem  Packages  Versions  Repos  Direct  Only transitive  Transitive uses
npm          10,021       ...    ...   4,602            5,419           57,682
go              666       ...    ...     365              301            1,331
maven         1,164       ...    ...   1,164     not recorded     not recorded

Search packages: [____________]

Top 20 npm    [ Most repos ] [ Most versions ]    [ ] include transitive
Package      Repos  Versions  Usages
eslint         105       ...     ...
```

Figures are approximate: they predate the alias, deleted-file and use rules above.

- Totals per ecosystem and overall, including unique transitive packages and
  transitive uses.
- Where only some repositories have transitive data, say how many.
- A top 20 per ecosystem, never across ecosystems (npm would take every place).
- "Most repos" shows what the estate is built on; "Most versions" shows sprawl.
- The top 20 counts direct rows only by default; "include transitive" counts all
  rows. The totals table always counts all rows.
- Search matches part of a name across ecosystems and lists ecosystem, package,
  repos and versions, each linking to the drill-down.
- The page notes that versions are those declared, which for ranges is the lowest
  allowed, and not necessarily what is installed.
- Linked from the header and `/dependencies/`.

### 4. `/dependencies/summary/{scope}?ecosystem=npm`

That ecosystem's totals, then every package, 100 per page. Sort by name, repos,
versions or usages; search by name; `include transitive` as above; CSV of the whole
filtered list. All state is in the query string.

## Routes

Declare `/dependencies/summary...` and `/dependencies/package...` before
`/dependencies/{id}`, or `summary` is read as a scope id.

## Delivery

One PR each, in this order, each with tests and a CHANGELOG entry under
`## Unreleased`:

1. `/osi/` grouping by file type.
2. Package drill-down with CSV.
3. Summary page with search and top 20.
4. Full list per ecosystem.

## Testing

- The counting rules as pure-function tests, including each anti-goal.
- Queries against a temporary database built through production code.
- Handlers called directly, plus the new routes in `test_web_endpoints.py`, run
  with a live kweb.

## Left to the builder

Query shape, template layout, display labels, how the version key is computed (reuse
the existing constraint classification rather than adding a second parser), and how
the expandable rows work.
