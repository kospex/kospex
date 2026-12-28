# /osi/ page load: page the individual files

Issue: [#577](https://github.com/kospex/kospex/issues/577).

## Overview

A bare `/osi/` on a large estate renders a row for every dependency file, about 14,000,
and DataTables only pages them after the browser has received them all. The page is
tens of MB. This change stops rendering the Individual Files table above a limit, then
brings the files back one file type at a time, paged on the server.

## Levels

1. **`/osi/` and `/osi/{id}`** show the status counts, coverage and the Dependency File
   Summary. The Individual Files table renders only for a single repository, or when the
   scope has at most `OSI_FILES_LISTED_MAX` (500) files. Above that a note says why. **Done in the first change.**
2. **`/osi/{id}?type=<type>` and `?filename=<name>`**, with `page`, `sort` and `q`: the
   existing table and columns, filtered, 100 a page, CSV download, server-rendered. The
   summary's type rows and filenames link to it. **Done in the second change.**
3. **`/dependencies/{repo_id}?file_path=`** is unchanged.

## Constraints

- `get_dependency_files()` still returns every file by default; the package pages rely on it.
  The filters will be optional arguments.
- The status counts, coverage and warnings stay for the whole scope, whatever the filter.
- Paging in the query string, as the package pages do (`changes/202612-package-summary-pages.md`).

## Level 2 as built

- `/osi/{id}?type=<label>` and/or `?filename=<exact base name>`; `q` filters on repository
  or path (any case); `sort` is `repo|file|last_commit|status|days_ago|extracted` and
  `order` `asc|desc` (default `days_ago`, smallest first); `page` counts from 1 and is
  clamped; 100 a page (`package_summary.PAGE_SIZE`). `download=true` gives every file in
  the view as CSV. A bad `sort`, `order` or `page`, or `download` without a type or name,
  is a 400, checked before anything is read.
- `type` is the label the summary shows (`dependency_file_types()` and `type_label()` use
  one rule), so a type's count and its list agree. `filename` is the exact base name, so
  `Cargo.toml` and `cargo.toml` stay separate names of one type, as in the summary.
- With a type or name, the page is about those files alone: the Dependency File Summary
  is not shown, a banner says "Showing dependencies for Type ...", and the status counts,
  "N dependency files found", the unsupported-files warning and the "not yet scanned"
  count come from the filtered files. The text filter `q` only narrows the rows listed.
  The browser's own table paging is off in this view.
- The "show how" command is the scope's `krunner osi`, which scans every supported file
  in the scope, so the filtered view says so. Limiting it to a type is #578.
- New module `src/kospex/osi_files.py` (filter, sort, CSV rows, URLs), pure and tested.

## Files changed (Level 1)

- `src/kospex_web.py`: `OSI_FILES_LISTED_MAX`, `osi_lists_files()`.
- `src/kweb2.py`: the `osi()` handler passes `files_listed` and sends no rows when false.
- `src/templates/osi.html`: the Individual Files card, or a note in its place.
- `tests/test_osi_lists_files.py`, `tests/test_osi_template.py`.

## Notes

- The server still reads and classifies every file to count them, so only the rendering
  is cheaper. Measure before moving that into SQL.
- The note on a large scope points at "view files" on a type, or a single repository.
