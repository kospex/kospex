# Currency column on the developer Technology View

## Overview
The Technology View table on `/developers/?author_email=` and `/developer/[BASE64_EMAIL]`
has a first column, **Currency**: Active, Aging, Stale or Dormant, shown as a coloured pill
(the style of the Extracted? column on `/osi/`, the colours of `/summary/`). The table's
search box filters on it, so a reader can see which technologies a developer works in now.

## Decision: Last Seen, not Days Active
Days Active is the span between a developer's first and last commit in a language, so it
cannot say whether they still work in it. Currency uses `last_seen` (days since their last
commit in that language) with `KospexUtils.development_status()`: Active up to 90 days,
Aging 91-180, Stale 181-365, Dormant over 365 (the function's "Unmaintained", labelled as
`/summary/` labels it).

## Files changed
- `src/kweb2.py` - `_developer_technology()` adds `currency` to each row.
- `src/templates/developer_view.html` - the column and pill; default sort moved to column 2.
- `tests/test_author_languages.py` - column order, and the band boundaries.
