# `krunner osi -type`: scan one dependency file type

Issue: [#578](https://github.com/kospex/kospex/issues/578). Follows
[#577](https://github.com/kospex/kospex/issues/577), which pages `/osi/` by file type.

## Problem

`krunner osi` scans every supported dependency file in a scope. When `/osi/` shows that
one type has files not yet scanned, the only fix was to scan the whole scope again.

## Behaviour

`krunner osi -all -type go.mod` and `krunner osi <scope> -type go.mod`. The type is a
label from the `/osi/` summary, matched ignoring case against `known_type_labels()`
(the registry's labels, then "Unrecognised files"). An unknown one exits 1 and lists
them. `extract_repo()` takes `file_type` and skips files whose `type_label()` differs,
the same rule the web page uses, so the CLI and the page agree on what a type is.

## What a typed run must not damage

| Risk | What happens |
|---|---|
| Saved rows of other files | `save_dependencies` demotes per repo and file path, so only the chosen type's rows change. No code was needed; a test pins it. |
| The extraction record | `record_outcome` replaces a repo's whole per-file map, so a typed run merges: it keeps entries of other types, drops the chosen type's old entries (a file may have gone) and adds the new ones. |
| `-next` ordering | The merge keeps the repo's examined time, so a partly scanned repo is not read as current. A repo never examined gets no record. |
| The full export | The CSV scope becomes `<scope>-<slug>`, where the slug is the label with each run of characters other than letters and digits turned into one `-` and the ends trimmed (`go.mod` is `go-mod`, `*.csproj` is `csproj`, `requirements files` is `requirements-files`), so `-all -type go.mod` writes `OSI-all-go-mod.csv` and cannot overwrite `OSI-all.csv`. The slug drops punctuation, so two labels could in principle share a name; a test fails if one ever does. |
| The queue | `-type` with `-next` is refused; the queue works whole repositories. |

## The `/osi/` "show how" command

A filtered `/osi/` view (`?type=` or `?filename=`) counts only that type's files as not yet
scanned, so its "show how" gives `krunner osi <scope> -type '<type>'`.

- `osi_fix_type(type, filename)` picks the type: the view's own, or the type a file name
  belongs to. It is only ever a label `known_type_labels()` lists, because the query string
  supplies it and the command is pasted into a shell. Anything else, and the catch-all
  "Unrecognised files" (nothing to scan), gives no `-type`, and no note.
- `osi_fix_commands(..., file_type)` appends `-type <label>` quoted with `shlex.quote`:
  `go.mod` stays bare, `requirements files` and `*.csproj` are quoted.
- The note reads "This scans only the files of type X in this scope", or for a file-name
  view "This scans every file of type X in this scope, not only those named Y".
- The unfiltered page is unchanged.

## Files

- `src/krunner.py`: the option, its checks, the merge, the export name.
- `src/kospex/osi_extract.py`: `extract_repo(..., file_type=)`.
- `src/kospex/dependencies/file_types.py`: `known_type_labels()`.
- `src/kospex_web.py`, `src/kweb2.py`, `src/templates/osi.html`: the "show how" command.
- `tests/test_osi_type_option.py`, `tests/test_osi_template.py`, `docs/krunner.md`, `CHANGELOG.md`.
