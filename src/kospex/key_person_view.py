"""Which authors kweb's /key-person/ page shows, and why each is on it.

Works on the rows of KospexQuery.key_person(top=None), which are ordered by
all-time authorship commits. Merge-only authors (0 commits) are never labelled.

Design: changes/202612-key-person-page.md
"""

TOP_CHOICES = ("5", "10", "all")
DEFAULT_TOP = 5
ALL_TIME = "All time"
ACTIVE = "Active"


def parse_top(value):
    """The ?top= value as an int, or None for all. Anything unknown is 5."""
    value = (value or "").strip().lower()
    if value not in TOP_CHOICES:
        return DEFAULT_TOP
    return None if value == "all" else int(value)


def build(authors, top):
    """Copies of the rows to show, in input order, each with a "label".

    With a top, only the top all-time and top active authors. With None, every
    author, and only the active ones are labelled.
    """
    all_time = {a["author"] for a in
                [a for a in authors if a["commits"] > 0][:top]}
    # sorted() is stable, so a tie keeps the all-time order
    active = {a["author"] for a in sorted(
        (a for a in authors if a["active_commits"] > 0),
        key=lambda a: -a["active_commits"])[:top]}

    rows = []
    for a in authors:
        labels = []
        if top is not None and a["author"] in all_time:
            labels.append(ALL_TIME)
        if a["author"] in active:
            labels.append(ACTIVE)
        if labels or top is None:
            rows.append({**a, "label": " · ".join(labels)})
    return rows


def heading(top):
    if top is None:
        return "All authors"
    return f"Top {top} of all time and top {top} active (last 90 days)"
