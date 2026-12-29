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

## Not in this change

The `/osi/` "not yet scanned ... show how" note still says the command cannot be limited
to a type. Showing `krunner osi <scope> -type '<type>'` there, quoted for the shell, is
a follow-on once this is released.

## Files

- `src/krunner.py`: the option, its checks, the merge, the export name.
- `src/kospex/osi_extract.py`: `extract_repo(..., file_type=)`.
- `src/kospex/dependencies/file_types.py`: `known_type_labels()`.
- `tests/test_osi_type_option.py`, `docs/krunner.md`, `CHANGELOG.md`.
