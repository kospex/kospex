# sca -out: refuse an existing file without -overwrite, and show progress

Status: implemented. Touches `kospex sca -out` (dependency file and `-dependabot`).

## Why

`kospex sca -dependabot FILE -out OUT` opened OUT for writing before it read the first
alert, which emptied an existing file with no warning. On any error, including Ctrl-C,
it then deleted OUT so a half-written file would not look complete. A failed run
therefore destroyed the previous result, and the message said `OUT was not written`.
`sca FILE -out results.csv` also replaced an existing file silently.

Separately, `-dependabot` printed nothing until 25 alerts had finished, and each alert
can need several deps.dev requests, so a run looked hung.

## What

### -overwrite

- An existing regular file at `-out` is refused unless `-overwrite` is given: a usage
  error, exit 2, before any lookups. Same wording as `krunner key-person` and
  `kospex snyk`: `OUT already exists. Add -overwrite to replace it.`
- `-overwrite` without `-out` is a usage error. `-package` still refuses `-out`.
- `-out` equal to the input file is refused with exit 1, even with `-overwrite`,
  checked through symlinks and hard links. Before, only `-dependabot` checked this.
- A device or pipe (`/dev/stdout`, `/dev/null`) is not a regular file, needs no
  `-overwrite`, and is written directly.

### Writing OUT

`kospex/atomic_output.py` (`atomic_output(path, newline)`): output goes to
`.kospex-<random>.tmp` beside the target and is renamed over it only when the run
succeeds. On any error, including Ctrl-C, the temporary file is removed and OUT is left
as it was. The temporary file is created with mode `"x"`, so it never follows or
truncates something already there (CWE-377).

- A symlink at `-out` is followed: the target is replaced, the link stays.
- A replaced file keeps its permissions.
- An `OSError` names OUT, not the temporary file.
- Both writers use it: `enrich_file` (JSONL) and the `sca FILE` CSV. A SIGKILL leaves a
  stray `.kospex-*.tmp`, which is safe to delete.

### Progress for -dependabot

On stderr:

```
Enriching 340 alerts from alerts.jsonl...
..........................................
25 of 340 alerts enriched...
```

- A start line with the alert count, then `N of M alerts enriched...` every 25 alerts.
- On a terminal only, a `.` for each request that goes to the network: deps.dev through
  `KospexQuery.on_fetch` (called where `url_fetches` is counted, never for a cache hit)
  and OSV through `OsvClient.on_request` (every HTTP attempt, retries included). The
  dots end their own line before the next message or an error. Piped or logged output
  has the lines but no dots.

## Breaking change

A script that reruns `sca -out` to the same filename now exits 2 until it passes
`-overwrite`. Noted in the CHANGELOG.

## Decisions

- **Exit 2, not 1, for an existing file.** It is a usage error, as in krunner and snyk.
  The same-file refusal stays exit 1, as it was.
- **No time-based progress.** Dots plus every-25 lines were enough in use. A heartbeat
  for a stalled run is not built.
- **The OSV `-next-clean` lookups stay uncached.** `querybatch` is a POST and cannot be
  keyed by URL. A cached "clean" can go stale, and a run is seconds to under a minute,
  so it was left alone. If it becomes a problem, an off-by-default
  `KOSPEX_OSV_CACHE_SECONDS` is the option, with the cache age shown in the summary.
- **A file that appears while a run is in progress is replaced** when `-overwrite` was
  not given, because the existence check is made once, up front. Not worth an
  exclusive-create dance for a run of seconds.

## Files

- `src/kospex/atomic_output.py` (new), `src/kospex/dependabot_enrich.py`,
  `src/kospex_cli.py` (`-overwrite`, `_check_sca_out`, progress),
  `src/kospex_query.py` (`on_fetch`), `src/kospex/integrations/osv/client.py`
  (`on_request`).
- Tests: `tests/test_sca_out_overwrite.py` (new), `test_sca_dependabot_cli.py`,
  `test_dependabot_enrich_file.py`, `test_url_cache_ttl.py`.
- Docs: `docs/sca-dependabot.md`, `CHANGELOG.md`.
