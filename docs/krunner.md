# krunner

The krunner command is used to run a command on all the git repos in a directory.
Most of the commands won't use the kospex database, with the notable exception of `git-pull`.

## git-pull

The format for this command is:

```bash
krunner git-pull DIRECTORY
```

By default, this will find all repos in DIRECTORY, pull each one as your user,
and sync it to the kospex database.

The pull is fast-forward only (`git pull --ff-only --no-rebase`), whatever your
`pull.rebase` / `pull.ff` settings say. If a repo can't be fast-forwarded,
because its remote history was rewritten or the clone has commits of its own, it
is left as it was, not synced, and listed as `GIT_ERROR` in the summary at the end.

**NOTE** — this will NOT download new repositories, it will only sync existing ones that are already on disk.

## osi

Run an open source inventory across all synced repos, extracting dependency
names and versions and enriching them via deps.dev. Lookups can be turned off;
see [Parsing without lookups](#parsing-without-lookups).

```bash
krunner osi -all
```

This is what refreshes `dependency_data` — syncing a repo does not. Note it reads
the file list from `file_metadata` rather than scanning disk, so a manifest
kospex has never tagged stays invisible however often you re-run it. See
[Refreshing data](refreshing-data) for the ordering rule.

You can also scope it to a server, org or repo:

```bash
krunner osi GIT_SERVER~ORG~REPO
```

### One file type

`-type` scans one type of dependency file, by the label the `/osi/` summary shows
(`go.mod`, `package.json`, `requirements files`). Use it when `/osi/` reports files of
one type not yet scanned and you do not want to scan the rest again:

```bash
krunner osi -all -type go.mod
krunner osi -all -type 'requirements files'
krunner osi GIT_SERVER~ORG -type '*.csproj'
```

Quote the label. Many hold spaces, a `*` or brackets (`'build.gradle(.kts)'`) that the
shell would otherwise act on; single quotes are safest. The case of the label does not
matter, and an unknown one lists the valid labels.
Files of other types are not read and their saved rows are left as they are. A repo
that has been examined keeps its record for the other types and its examined time, so
`-next` still treats it as only partly scanned; a repo never examined gets no record.
The CSV export is named for the scope and the type, with punctuation and spaces turned
into `-` (`go.mod` gives `OSI-all-go-mod.csv`, `'*.csproj'` gives `OSI-all-csproj.csv`), so it
never replaces the full `-all` export. It cannot be combined with `-next`, which works a
queue of whole repositories.

If a repo runs off a non-default branch (e.g. `development` rather than `main`),
see [Scanning a non-default branch](branch-aware-sync) for how to get an
accurate inventory.

### Parsing without lookups

`-no-enrich` extracts and saves the dependencies without contacting anything:
no deps.dev, no PyPI. It works with `-all`, a scope, and `-next`.

```bash
krunner osi -no-enrich -all
```

The rows show on `/osi/` and `/dependencies/` as **not checked**, with no
advisories, versions behind or release dates. A later `krunner osi` with
lookups on replaces them.

To make that the default on a machine, set `KOSPEX_DEPS_ENRICH=false` in the
environment or in `~/kospex/kospex.env`. `-enrich` then turns lookups back on
for one run. The flag beats the environment variable, which beats
`kospex.env`; the default is to look packages up.

**Rows that were already looked up.** A row is saved per commit. When a run
with lookups off parses a file at a commit that was already looked up, those
rows keep their earlier lookup and its date. Rows for a new commit are saved
not checked, because the file may have changed. Before such a run starts,
`krunner osi` reports how many current rows in its scope were looked up
before:

```
No current dependency rows in this scope have been looked up.
```

or

```
Warning: 412 current dependency rows in this scope were looked up before (most recently 2026-11-03 09:12:44 UTC). ...
```

On a machine set up with `KOSPEX_DEPS_ENRICH=false` from the start, it should
always be the first.

**In the web UI.** `/dependencies/` shows when its rows were last checked,
and turns that orange when the oldest check is over two days old or some rows
have no check date. Rows parsed with lookups off have no check date, so they
are listed under **No check date recorded** as *Parsed with lookups off*.
Rows that kept an earlier lookup show its date and go orange as it ages, as
they do when `krunner osi` hasn't run for a while.

### Private packages

An organisation's own packages are usually named after it: a Maven groupId
under its reverse domain, a Go module under its Git host. Those names mean
nothing to deps.dev, and there's no reason to send them. List their prefixes
in `KOSPEX_DEPS_PRIVATE`, in the environment or `~/kospex/kospex.env`:

```
KOSPEX_DEPS_PRIVATE=maven:com.example,go:github.com/example,go:git.example.internal
```

A package whose name matches is never looked up, with or without `-enrich`.
Its rows are saved with the resolution `private_skipped` and no lookup data,
and kweb shows them as **Private**.

- **Entries** are `ecosystem:prefix`, comma-separated. `maven` and `go` are
  supported; another ecosystem is an error, not ignored.
- **A prefix matches at a boundary,** ignoring case. For Maven that is `.` or
  `:`, so `com.example` matches `com.example:core` and
  `com.example.platform:auth` but not `com.examples:x`. A whole
  `group:artifact` matches only that artifact. For Go it is `/`, so
  `github.com/example` matches `github.com/example/lib/v2` but not
  `github.com/examples/x`.
- **Gradle** is covered by `maven:` entries (`gradle:` is accepted too):
  kospex records Gradle dependencies, platforms and plugins as Maven
  coordinates. A plugin is named by its id, so `com.example.conventions` is
  covered by `maven:com.example`, but a plugin id outside the domain, such as
  `example-conventions`, needs its own entry.
- **`GOPRIVATE`** in the environment is honoured for Go modules too, with
  Go's own glob syntax (`*.example.internal,github.com/example/*`). Only the
  environment is read: a value saved with `go env -w` is not, so export it
  (`export GOPRIVATE=$(go env GOPRIVATE)`).
- **Entries are prefixes, not globs.** An entry containing `*`, `?` or `[` is
  an error; put Go globs in `GOPRIVATE`.
- **Imported BOMs and platforms** are checked before they are fetched. A
  private BOM is not fetched, so the rows that take their version from it
  stay `no_version`.

When prefixes are set, `krunner osi` reports them before it starts, and
checks whether any current row in its scope that matches one was looked up
before, which means the name was already sent:

```
Private packages: 3 prefixes (maven 1, go 2) from KOSPEX_DEPS_PRIVATE; GOPRIVATE set.
No current rows matching a private prefix have been looked up.
```

or

```
Warning: 12 current dependency rows in this scope match a private prefix and were looked up before (most recently 2026-11-02 08:14 UTC).
```

The run goes ahead either way, and those rows are saved as `private_skipped`.
To keep names private from the first run on a new machine, set the prefixes
before running `krunner osi` with lookups on. If you don't know them yet,
run with `-no-enrich` first and read the names from the saved rows.

## key-person

The `kospex key-person` table for every repo in scope: the top N authors by
commits (default 4), plus any of the top N active authors (last 90 days) not
already listed. Give exactly one scope:

```bash
krunner key-person -all
krunner key-person -org github.com~kospex
krunner key-person -server github.com
krunner key-person github.com~kospex~kospex
```

Merge commits are counted in their own `merges` column, not as commits.
`-days N` changes the active window, `-top N` changes N, and `-all-authors`
lists every author.

Because two lists are merged, a repo can show **up to 2N people**: 8 with the
default `-top 4`. There are fewer when the same people lead both lists, or when
fewer than N authors committed in the window. In the CSV, `in_top_all_time` and
`in_top_active` show which list each person came from (1 for yes, 0 for no).

## bus-factor

The bus factor of each repo in scope: the fewest authors whose commits make up
at least 50% of the repo's commits. It is calculated for all time and for the
last 90 days.

```bash
krunner bus-factor -all
krunner bus-factor -org github.com~kospex -threshold 50,80 -days 180
```

- `-threshold` takes up to three whole-number percentages.
- Merge commits are not counted.
- A repo with no commits in the window has no active bus factor, which is shown
  as `-` and left blank in the CSV.

The table shows the bus factor **with bots excluded**, next to the bots' share
of commits (`bot %`). The CSV has both variants for each threshold:
`bus_factor_50` counts every author, and `human_bus_factor_50` leaves bots out.

Authors are counted by email address. One person who commits under two
addresses counts as two authors, which raises the bus factor.

### CSV output

`key-person` and `bus-factor` both show a table by default and write no file.

- `-out FILENAME` also writes the CSV. An existing file is kept unless you add
  `-overwrite`.
- `-stdout` writes **only** the CSV, to stdout, so another process can read it.
  Progress and the summary go to stderr.

```bash
krunner bus-factor -all -threshold 50,80 -stdout > bus-factor.csv
krunner key-person -org github.com~kospex -out key-people.csv
```

`repo_id` is the first column. Numbers have no `%`, and dates are ISO-8601 UTC.
Every row carries the window (`active_days`) and a `generated_at` time.

#### Spreadsheet-safe by default, and `-raw`

Author emails come from git commits, and anyone who can commit can put any text
there, including a spreadsheet formula such as `=HYPERLINK(...)`. Opening such a
CSV in Excel, Google Sheets or LibreOffice could run that formula (CSV formula
injection, CWE-1236).

So by default, any text value starting with `=`, `+`, `-`, `@`, a tab or a
carriage return gets a leading `'`. A spreadsheet then shows it as text.
Numbers, including negative ones, are never changed.

The cost is that an escaped value no longer matches the kospex DB exactly. A
program that joins the CSV back to `commits.author_email` should ask for the
values as stored, with `-raw`:

```bash
krunner key-person -all -stdout -raw | other-tool
```

Don't open a `-raw` file in a spreadsheet unless you trust every committer in
scope. `-raw` needs `-out` or `-stdout`, because the on-screen table is never
escaped. It shows every value literally.

## find-docker

This command finds files with the naming convention of `Dockerfile` and `docker-*.yml`.

```bash
krunner find-docker DIRECTORY
```

Useful additional switches:

- `-images` — will attempt to extract the image names from any of the files and provide a summary of the container registry as well.

So, if you want to find all the docker files and images, run the following command:

```bash
krunner find-docker -images DIRECTORY
```
