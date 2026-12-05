# Key Person page: breadcrumb, Top N selector, all-time / active labels

Status: built. Page: `/key-person/{repo_id}` (`?top=5|10|all`).

Files: `src/kospex/key_person_view.py` (selection, labels, heading),
`src/kweb2.py`, `src/templates/key_person.html`, `src/templates/repo_view.html`
(a "Key person" link after "Commit and Tenure statistics", added after the
design, with a help line), `docs/kweb/index.md`, `CHANGELOG.md`,
`tests/test_key_person_view.py`, `tests/test_key_person_page.py`.

Also added after the design: under the table heading, the all-time and active
(90 days) bus factor with a short explanation. The figures are
`authorship.bus_factor_row`'s at 50%, bots and merges excluded, so they match
`krunner bus-factor`.

## Why

The page mixes the top authors of all time with the top active authors in one
table without saying which is which. It should show that, let the reader widen
the list, and match the Developers page.

## Changes

- **Header:** `_breadcrumb.html` and `_scope_label.html` via
  `KospexWeb.scope_context(..., "Key Person")`, heading "Key Person", styled as
  on `developers.html`.
- **Removed:** the Commit Summary section, including its "View commits" link.
- **Selector:** "Show top: 5 / 10 / All", as `?top=`. Default 5. Any other value
  means 5.
- **Table:** the current Key People table with the same sort, plus a "Top N in"
  column after Author showing `All time`, `Active` or both.
- **Column order:** Author, Top N in, Commits, Merges, % Commits, Active
  Commits, % Active, Tenure (Years), First Commit, Last Commit.
- **Heading above it:** "Top 5 of all time and top 5 active (last 90 days)".
- **All:** every author, heading "All authors". The column is headed "Active"
  and marks authors with a commit in the last 90 days.
- **Developer Status:** unchanged.

"Active" and "All time" both need at least one non-merge commit in that window,
so a merge-only author is never labelled.

## Approaches

- Two tables (all time, active): each heading exact, but someone in both appears
  twice.
- **One table with a label column (chosen):** easy to see who is both.

## Constraints and builder's calls

- `kospex key-person` and `krunner key-person` output does not change. The web
  labels come from a pure function over `KospexQuery.key_person(top=None)`.
- Tests cover that function (ties, merge-only authors, fewer authors than N,
  All, bad `top`) and the route's rendering.
- CHANGELOG entry under `## Unreleased` in the same PR.
