# Author domains: links to the authors, and a faster all-time list

## Overview

`/meta/author-domains` listed each author email domain with a count of addresses, and
nothing more. Each domain now links to `/meta/author-domains/<domain>`, which lists every
author address at it. The all-time list also loads much faster.

## Why it was slow

`KospexQuery.email_domains()` ran `COUNT(DISTINCT author_email)` grouped by domain over
the whole `commits` table. On a DB with 1.5M commits and 80k distinct addresses that took
about 3.5s.

All time, across every repo, only needs the distinct addresses. `developer_stats` already
holds them, one row per repo and author (about 100k rows), and `refresh_developer_stats()`
rebuilds a repo's rows at the end of every `sync_repo()`. The same query on it takes about
0.2s, and returned identical domain counts on the dev DB.

## Files changed

- `src/kospex_query.py` - `email_domains()` reads `developer_stats` when there is no
  `repo_id` and no `days`; otherwise still `commits`. New `domain_authors(domain, days)`.
- `src/kweb2.py` - new route `/meta/author-domains/{domain}`; `days` must be a whole
  number of 1 or more, else 400.
- `src/templates/meta-author-domains.html` - domain links, keeping `?days=`.
- `src/templates/meta-author-domain.html` - new: author, commits, repos, last commit; each
  address links to `/developers/?author_email=`.
- `tests/test_author_domains.py`.

## Usage

`/meta/author-domains`, then click a domain. `?days=365` on either page limits it to
commits in that window.

## Notes

- The domain is matched exactly as `email_domains()` groups it (text after the first `@`,
  case-sensitive), so `acme.com` does not match `notacme.com`, and the list and detail
  counts agree.
- The all-time view is only as complete as `developer_stats`. A repo synced before that
  table existed, or whose stats were never rebuilt, is missing until
  `kospex rebuild developer-stats` is run for it.
- A `days` window still reads `commits` (about 3.5s on the DB above), because
  `developer_stats` has no per-commit dates. Using `last_commit` as a proxy would be faster
  but could differ from the commit-based count.
