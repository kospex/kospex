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
   summary's type rows and filenames link to it. *Not yet built.*
3. **`/dependencies/{repo_id}?file_path=`** is unchanged.

## Constraints

- `get_dependency_files()` still returns every file by default; the package pages rely on it.
  The filters will be optional arguments.
- The status counts, coverage and warnings stay for the whole scope, whatever the filter.
- Paging in the query string, as the package pages do (`changes/202612-package-summary-pages.md`).

## Files changed (Level 1)

- `src/kospex_web.py`: `OSI_FILES_LISTED_MAX`, `osi_lists_files()`.
- `src/kweb2.py`: the `osi()` handler passes `files_listed` and sends no rows when false.
- `src/templates/osi.html`: the Individual Files card, or a note in its place.
- `tests/test_osi_lists_files.py`, `tests/test_osi_template.py`.

## Notes

- The server still reads and classifies every file to count them, so only the rendering
  is cheaper. Measure before moving that into SQL.
- Until Level 2 lands, the note points at a single repository, the only way to see the
  files of a large scope. Do not release Level 1 without Level 2.
