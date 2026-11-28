# /repos/: status circles, linked from the summary

Status: implemented. Plan: `202611-repos-page-status-circles-plan.md`. Follows `202611-developers-page-paging-search.md`.

## Intent

The circles show the relative state of all repos at a glance. An org owner can look at
their repos this way and start thinking about maintenance. On an engagement it is the
first step in understanding where development is occurring.

## Goals

- The repository circles on `/` and `/summary/` open that status's repos, in the same scope.
- `/repos/` shows the same circles, scoped by the path, as `/developers/` does.
- Status counts agree with `/summary/` for the same scope.

## Non-goals

- Tech landscape for a status ("show the tech landscape for active repositories"). To
  think about later. The technology chart keeps covering the whole scope.
- Search, sorting or paging on the server.
- The JSON API, the CLI, `/summary2/` and `/developers/active/`.

## Approaches

| Approach | For | Against |
|---|---|---|
| **A. Server filters by status, browser sorts, searches and pages (chosen)** | Shareable URLs, least change, instant search stays | About 6 MB at 5,000 repos |
| B. Server-side pages, as `/developers/` | Small at any size | Needs its own search box and sort links |
| C. Filter in the browser | Least work | Every status downloads everything; unlike `/developers/` |

The largest org seen at a client site is about 1,500 repos, so the browser can still page.

## Page

```
github.com / kospex / Repositories                 breadcrumb (server and org)
Repositories
N repositories                                     link to the unfiltered list

      ( 2 )     ( 0 )     ( 0 )     ( 1 )          each opens that status
      Active    Aging     Stale     Dormant

Developers: 4 active · 1 aging · 0 stale · 7 dormant

<table>
<Developer Status and Repo Maintenance Status tables are gone>
<Observed technologies chart, for an org, as today>
```

- No `status` (or `status=all`) lists everything, with no circle marked.
- `?status=active|aging|stale|unmaintained`, case-insensitive. Anything else is a 400.
- A status list is titled in its circle's colour, with its count. "Unmaintained" reads
  as **Dormant**.
- The circles describe the whole scope, whatever status is open.
- Each developer figure has a dot in its status colour.
- With no status, the developer line covers the whole scope, and each figure opens that
  list on `/developers/`, in the same scope.
- With a status open, the line reads "Developers of these repos" and counts everyone who
  authored a commit in those repos. Each person's status is from their latest commit in
  any repo in the page's scope, so it shows who is still around to ask. Judged only on
  the listed repos, a stale list could have no active developers by definition.
- The filtered figures are plain text: `/developers/` has no repo status filter yet.
- All-repos and server pages show `org/repo` as the name, so it can be searched and
  sorted. A repo with no org shows its name alone. Org pages show the name alone.
- The org's external link and graph link stay.

## Scope

- Scope is in the path: `/repos/`, `/repos/github.com`, `/repos/github.com~kospex`.
- `?org_key=` and `?server=` keep working. A path ID wins.
- A repo scope (`/repos/{repo_id}` or `?repo_id=`) redirects to `/repo/{repo_id}`.
  Today it lists every repo.
- An unknown scope is a 404. So is a base64 email, which today lists everything.

## Summary page (and `/`)

- The repository circles link to `/repos/{scope}?status=`, with the developer circles'
  hover and focus effect.
- The repository "Total" keeps the scope too.
- On a repo summary these links arrive at `/repo/{repo_id}` through the redirect.

## Data

- A repo's status comes from its latest commit, read from `developer_stats`.
- A repo whose stats are missing or out of date is read from `commits`; every other repo
  still comes from `developer_stats`. This applies to the rows, the active developer
  column and the developer line. Today one such repo sends the whole page to `commits`.
- As on `/developers/`, with more than 400 such repos the whole page reads `commits`.
- While there is such a gap, `/summary/` (which has no fallback) can differ from this page.

## Constraints

- SQL must run on SQLite 3.26.
- No database migration.
- A CHANGELOG entry under Unreleased goes in the same PR.

## Left to the builder

Query method names, template layout, how the shared circle CSS and scope helpers are
reused, and what an empty status list says.
