# The kospex database

kospex keeps its data in one SQLite file, `~/kospex/kospex.db` by default (see
[Configuration](configuration)). `kospex db` shows its state, backs it up and sets
its journal mode.

```bash
kospex db status          # size, journal mode, schema version, free disk, backups
kospex db backup          # a verified, single-file backup
kospex db journal-mode    # the journal mode, and how to change it
```

These work whether or not the database schema is up to date.

## Backups

```bash
kospex db backup                      # a backup in the backup folder
kospex db backup -label pre-upgrade   # ...with a name saying why
kospex db backup -out /tmp/copy.db    # a file, or a folder to put it in
kospex db backup -list
kospex db backup -prune -keep 3       # shows what would be deleted
kospex db backup -prune -keep 3 -apply
```

You can take a backup while kospex is running. Each one is a single file, checked
with SQLite's `quick_check` before it is kept. A backup that fails leaves nothing
behind, and an existing file is never overwritten. It needs free space for the
database plus 10%.

- **Where:** `backups/` beside the database, so `~/kospex/backups/` by default.
- **Names:** `kospex-YYYYMMDD-HHMMSS.db`, or `kospex-YYYYMMDD-HHMMSS-LABEL.db`, in
  local time. A label is 1 to 40 characters from `A-Z a-z 0-9 . _ -`. The first part
  follows the database's file name.
- **Pruning** keeps the newest backups you ask for and deletes older ones without a
  label. Labelled backups, and copies made elsewhere with `-out`, are never deleted.
- **Ctrl-C** takes effect once the copy step ends.
- In `delete` mode, writes wait, and may fail, until the backup finishes.

`cp kospex.db` is **not** a backup in WAL mode while anything has the database open:
recent changes may still be in the `-wal` file.

### Restoring

There is no restore command. By hand:

1. Stop kweb, `kospex-agent` and any other kospex command.
2. Delete `kospex.db-wal`, `kospex.db-shm` and `kospex.db-journal` if they exist.
3. Copy the backup into place as `kospex.db`.
4. A backup is in `delete` mode, so switch back to WAL if you use it:
   `kospex db journal-mode wal -apply`.

## Journal mode: delete or WAL

In `delete` mode, something that is only reading can make a write fail with
`database is locked`. A sync that fails this way can leave a repository with
commits missing. WAL (write-ahead log) mode lets reading and writing happen at the
same time. There is still **one writer at a time**: a second writer waits up to five
seconds and then gets `database is locked`.

**New databases use WAL. Existing databases keep their mode until you change it:**

```bash
kospex db backup                      # first
kospex db journal-mode wal            # says what would change
kospex db journal-mode wal -apply
```

`kospex db journal-mode delete -apply` switches back. Switching needs the database
to be free: stop kweb, `kospex-agent` and other kospex commands.

### Before using WAL

- **It does not work on network filesystems** (NFS, SMB). If your `~/kospex` is on
  one, run `kospex db journal-mode delete -apply`, including for a new database.
- `kospex.db-wal` and `kospex.db-shm` sit beside the database and are part of it.
- Anything reading the database may need write access to its folder.
- Do not share a database between your computer and a container or virtual machine
  through a shared folder.
- A read that is left open stops the `-wal` file being folded back into the
  database, so it grows until that read ends.

### SQLite versions

SQLite 3.7.0 to 3.51.2 have a rare bug that can corrupt a WAL database when two
connections write or checkpoint at the same instant
([sqlite.org/wal.html](https://www.sqlite.org/wal.html)). It is fixed in 3.51.3,
3.50.7 and 3.44.6. `kospex db status` shows the version you are running. Regular
backups are the protection.
