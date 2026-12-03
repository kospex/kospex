"""Rows, labels and heading of kweb's /key-person/ page.

Design: changes/202612-key-person-page.md
"""
import pytest

from kospex import key_person_view as view


def _a(name, commits, active=0):
    return {"author": name, "commits": commits, "active_commits": active}


def _labels(authors, top):
    return {r["author"]: r["label"] for r in view.build(authors, top)}


@pytest.mark.parametrize("value,expected", [
    (None, 5), ("5", 5), ("10", 10), ("all", None), ("ALL", None),
    ("0", 5), ("7", 5), ("abc", 5), ("", 5)])
def test_parse_top(value, expected):
    assert view.parse_top(value) == expected


def test_labels_and_extra_active_rows():
    authors = [_a("a", 100, 50)] + [_a(n, c) for n, c in zip("bcde", (90, 80, 70, 60))] + [
        _a("f", 10, 9), _a("g", 5)]
    assert _labels(authors, 5) == {
        "a": "All time · Active", "b": "All time", "c": "All time",
        "d": "All time", "e": "All time", "f": "Active"}


def test_active_tie_goes_to_more_all_time_commits():
    authors = [_a(f"t{i}", 100 - i) for i in range(5)] + [
        _a(f"x{i}", 50 - i, 3) for i in range(6)]
    got = _labels(authors, 5)
    assert [n for n, label in got.items() if label == "Active"] == [
        "x0", "x1", "x2", "x3", "x4"]
    assert "x5" not in got


def test_merge_only_authors_are_never_labelled():
    assert view.build([_a("m", 0)], 5) == []
    assert _labels([_a("m", 0)], None) == {"m": ""}


def test_nobody_active():
    authors = [_a(f"t{i}", 10 - i) for i in range(7)]
    assert list(_labels(authors, 5).values()) == ["All time"] * 5


def test_all_marks_only_active_and_keeps_everyone():
    assert _labels([_a("a", 9, 1), _a("b", 8)], None) == {"a": "Active", "b": ""}


def test_input_rows_are_not_mutated():
    authors = [_a("a", 1)]
    view.build(authors, 5)
    assert "label" not in authors[0]


def test_heading():
    assert view.heading(5) == "Top 5 of all time and top 5 active (last 90 days)"
    assert view.heading(10) == "Top 10 of all time and top 10 active (last 90 days)"
    assert view.heading(None) == "All authors"
