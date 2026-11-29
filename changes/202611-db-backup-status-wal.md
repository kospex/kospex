# `kospex db`: status, backup and WAL

**Status:** design, not yet implemented
**Issues:** #119 (WAL). Helps #305 (a crashed sync loses commits).
**Replaces:** `changes/202607-sqlite-wal-busy-timeout.md`

## Intent

A sync can fail with `database is locked` because something is only reading the database,
and the failure can leave a repo with permanently missing commits (#305). WAL lets reads
and writes happen together. WAL also makes the documented backup, `cp kospex.db`, unsafe:
with the database open, rows still in the `-wal` file are not copied. So WAL ships with a
safe backup command and a way to see which mode a database is in.

## Goals

- New databases use WAL.
- Existing databases change only when the user asks.
- One command takes a verified, single-file backup while kospex is running.
- One command shows the state of the database.
- Old backups can be listed and pruned without guessing which are safe.

## Non-goals

- `db restore`, `db check`, `db compact` (later).
- Scheduled, compressed or incremental backups.
- `busy_timeout`: Python's `sqlite3` already applies 5000ms.
- A connection helper: the journal mode is stored in the file, so connections need nothing.
- Changing how sync writes (#305, #306).
- Offering a backup from `upgrade-db`, or changing the `database is locked` error.

## Approaches

| | For | Against |
|---|---|---|
| **A. `kospex db` group (chosen)** | One place for status, backup, mode, and later restore and check | A new top-level command |
| B. Options on `upgrade-db` and `system-status` | Nothing new at the top level | `upgrade-db` is for migrations; backup has no natural home |

For existing databases:

| | For | Against |
|---|---|---|
| Switch on first connection (the 202607 plan) | Everyone benefits at once | Silently breaks `cp` backups; changes a populated database unasked |
| **Switch only on request (chosen)** | Same rule as migrations; the user learns about backups first | Locking continues until they switch |

A migration is not an option: SQLite cannot change journal mode inside a transaction, and
the migrator wraps every migration in one.

## Commands

All three only ever act on the configured database (`HabitatConfig`). If it does not
exist they say so and exit 1. Every `kospex` command creates a missing database at
import, so one that was empty before this run (`LAST_BOOTSTRAP["was_empty"]`) counts as
not existing.
CLI startup is not restructured, so a second run finds the empty database it left; `status`
and `backup` print the database's path and repository count so that is visible.

None of them requires migrations to be up to date.

### `kospex db status`

Changes nothing beyond what every `kospex` command does at startup. Shows:

- path and size, and the size of the `-wal` file if there is one
- the SQLite version in use
- journal mode, and for `delete` mode the command to switch
- schema version and pending migrations (from `db_status()`)
- free space on the database's disk
- managed backups: count, total size, age of the newest
- other files beside the database named `<database file name>.*` or
  `<database file name>-*` (not `-wal`, `-shm` or `-journal`): count and size, described
  as not managed

`db_status()` gains `journal_mode`, and `kospex system-status` prints it, with the same
hint when it is `delete`.

### `kospex db backup`

```
kospex db backup                      # a backup in the backup folder
kospex db backup -label pre-0016      # ...with a name saying why
kospex db backup -out PATH            # a file, or a folder to put it in
kospex db backup -list
kospex db backup -prune -keep 3       # dry run
kospex db backup -prune -keep 3 -apply
```

- **Backup folder:** `backups/` beside the database, so `~/kospex/backups/` by default.
  Created when first needed.
- **Name:** `STEM-YYYYMMDD-HHMMSS.db`, or `STEM-YYYYMMDD-HHMMSS-LABEL.db`, local time,
  where `STEM` is the database file's name without `.db` (`kospex` by default). `-list`,
  `-prune` and `status` only count the current database's stem, so backups of a scratch
  copy never push out backups of the real one.
- **Label:** 1 to 40 characters from `A-Z a-z 0-9 . _ -`.
- **Never overwrites.** An existing target is an error.
- **Space:** refuses unless the target disk has the size of the database plus its `-wal`
  file, plus 10%.
- **Copy:** Python's `Connection.backup()` in one step, so the copy is of one moment.
  Not `VACUUM INTO`, which needs SQLite 3.27 (kospex supports 3.26).
- **Single file:** a copy of a WAL database is itself in WAL mode. Set the copy to
  `delete` mode so there are no sidecar files to keep with it.
- **Verify:** `PRAGMA quick_check` on the copy, always.
- **All or nothing:** write to `NAME.partial`, rename after verification. On any failure
  or Ctrl-C, remove the partial file and exit non-zero.
- **Giving up:** `backup()` retries a locked database forever, whatever the connection
  timeout. Abort from its `progress` callback after 60 seconds of nothing but busy or
  locked results.
- **Ctrl-C** is only acted on when the single copy step returns. Say so when starting.
- **Permissions:** the copy gets the database file's mode.
- **In `delete` mode**, print first that writes will wait, and may fail, until the backup
  finishes.
- On success, print the path, size and time taken.

**`-list`:** managed backups, newest first, with size, age and label. A managed backup is a
file in the backup folder whose name matches the pattern above. Anything else is ignored.

**`-prune -keep N`:** deletes all but the newest N **unlabelled** managed backups, ordered
by the time in the name. `N` is 1 or more and required. Labelled backups were kept for a
reason and are never pruned; neither is anything outside the folder, including `-out`
copies made elsewhere. Without `-apply` it lists what would go and deletes nothing.

`-list`, `-prune` and taking a backup are mutually exclusive. `-keep` and `-apply` only
work with `-prune`.

### `kospex db journal-mode [wal|delete] [-apply]`

- With no mode, print the current one and the command that changes it.
- With a mode and no `-apply`, say what would change. For `wal`, include the caveats
  below and suggest `kospex db backup`.
- With `-apply`, switch, then read the mode back and fail if it is not what was asked.
- Already in that mode: say so, exit 0.
- If the database is in use, explain and exit 1. Switching to `wal` fails while anything
  is reading. Switching back to `delete` fails while another connection that has read the
  database is still open, even idle, so the message says to stop kweb, `kospex-agent` and
  other kospex commands.
- The CLI opens its own connection at import. Switch on that connection, or close it
  first, so the command does not block itself.

## New databases

`connect_or_create_kospex_db()` sets WAL when the database file did not exist, or has no
tables at all. This is narrower than its `new_db` flag, which also covers a populated
file with no `kospex_config` table: that one is left in its current mode. If setting WAL
fails or SQLite returns another mode, carry on. No setting turns this off (decided):
someone on a network filesystem switches back with `journal-mode delete -apply`.

## WAL caveats, to document

- It does not work on network filesystems (NFS, SMB). Use `journal-mode delete` there.
- `kospex.db-wal` and `kospex.db-shm` sit beside the database and are part of it.
- Anything reading the database may need write access to its folder.
- Copying `kospex.db` alone is not a backup while anything has it open.
- Restoring by hand: stop everything, delete the old `-wal`, `-shm` and `-journal` files,
  then put the backup in place as `kospex.db`. A backup is in `delete` mode, so switch to WAL again.
- WAL removes reader/writer blocking only. Two writers still take turns.
- Do not share a database between a host and a container or VM through a shared folder
  (inferred from WAL needing shared memory; SQLite's pages do not mention containers).

## Performance and integrity

Measured on copies of a 5.4 GB database, macOS, SQLite 3.50.4, `synchronous=FULL` in
both modes:

| | `delete` | WAL |
|---|---|---|
| 5,000 rows, one commit each (how sync writes today) | 2.76 s | 0.34 s |
| 200,000 rows, one transaction | 0.47 s | 0.44 s |
| Reads, 70 ms to 29 s | no clear difference either way | |

- A read left open stops checkpoints, so `-wal` grows until it closes.
- Durability is unchanged: keep `synchronous=FULL`.
- **New failure:** a connection that has read, and writes after another connection has
  committed, gets `database is locked` at once; no timeout applies. Audited while planning:
  - four transactions read before writing (`refresh_developer_stats`, which every sync
    runs, and three in `org_sync_manifest`). Reproduced; they must take the write lock
    first (`BEGIN IMMEDIATE`).
  - the one loop that writes while iterating a query is in `kospex hotspot`, which
    already crashes before reaching it (not part of this change).
- **SQLite's WAL-reset bug** (sqlite.org/wal.html): versions 3.7.0 to 3.51.2 can corrupt a
  WAL database when two connections write or checkpoint at the same instant. Fixed in
  3.51.3, 3.50.7 and 3.44.6. SQLite calls it very rare. Document it, with backups as the
  protection; do not gate WAL on the version.
- WAL does not make a sync atomic: a sync that crashes still leaves part of its work (#305).

## Documentation

- Replace `cp ~/kospex/kospex.db ...` backup advice in `docs/refreshing-data.md`,
  `docs/kospex-cache-queries.md` and `docs/configuration.md` with `kospex db backup`
  (check each: the last copies the database to experiment on it).
- A docs page for `kospex db`, `docs/configuration.md` for the backup folder.
- The `upgrade-db` warning names `kospex db backup`.
- CHANGELOG under `## Unreleased`, and CLAUDE.md's command list.

## Code

- `src/kospex/db/backup.py`: backup, list and prune, as functions taking paths, with no
  CLI output.
- `src/kospex/db/journal.py`: read and switch the mode.
- `src/kospex/db/transaction.py`: a transaction that takes the write lock first.
- `src/kospex/db/health.py`: `journal_mode`.
- `src/kospex/db/cli.py` (new): the `db` group. It must not import `kospex_cli`.
- `src/kospex_cli.py`: registers the group, passes its connection in `ctx.obj["db_conn"]`
  and shows the journal mode in `system-status`.
- `src/kospex_schema.py`: WAL for new databases.
- Keep imports inside functions where `kospex.db` would otherwise cycle.

## Tests

- A backup taken while a writer connection holds committed rows in the `-wal` file
  contains them, is one file, is in `delete` mode and passes `quick_check`.
- A failed or interrupted backup leaves neither the target nor a partial file.
- A database held under an exclusive lock makes the backup give up (with the limit
  shortened for the test).
- A file with tables but no `kospex_config` keeps its journal mode.
- Existing target, bad label, too little space, missing database: each errors and writes
  nothing.
- Prune keeps the newest N unlabelled, never touches labelled or unmanaged files, and
  deletes nothing without `-apply`.
- Journal mode: dry run changes nothing; `-apply` switches both ways; a database in use
  gives the message and exit 1.
- A new database is WAL; opening an existing `delete` database leaves it `delete`.
- Each of the four transactions gets a test with a second connection committing mid-way.
- The suite already runs on SQLite functions capped at 3.26. Check tests that copy a
  database file, since new test databases will now be WAL.

## Left to the builder

- Output layout and wording.
- Whether `status` and `backup -list` print tables or lines (identifier tables go through
  `KospexUtils.print_table`).
