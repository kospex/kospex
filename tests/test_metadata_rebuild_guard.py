"""Tests for the version-aware file_metadata rebuild guard.

needs_metadata_rebuild() decides whether file_metadata must be rebuilt for a
repo, given what was recorded at the last successful sync (repos provenance
columns) vs the current HEAD + panopticas/scc versions. Rebuild when the HEAD
moved OR a tool version changed OR nothing was recorded yet OR force.
"""
from kospex_core import needs_metadata_rebuild

_CURRENT = {"hash": "h2", "panopticas_version": "0.0.16", "scc_version": "3.7.0"}


def test_force_always_rebuilds():
    recorded = dict(_CURRENT)
    needed, reason = needs_metadata_rebuild(recorded, _CURRENT, force=True)
    assert needed is True
    assert "force" in reason.lower()


def test_up_to_date_skips():
    recorded = dict(_CURRENT)
    needed, reason = needs_metadata_rebuild(recorded, _CURRENT)
    assert needed is False


def test_never_recorded_rebuilds():
    recorded = {"hash": None, "panopticas_version": None, "scc_version": None}
    needed, reason = needs_metadata_rebuild(recorded, _CURRENT)
    assert needed is True


def test_head_moved_rebuilds():
    recorded = {**_CURRENT, "hash": "h1"}
    needed, reason = needs_metadata_rebuild(recorded, _CURRENT)
    assert needed is True
    assert "hash" in reason.lower() or "head" in reason.lower()


def test_panopticas_bump_rebuilds_and_names_versions():
    recorded = {**_CURRENT, "panopticas_version": "0.0.15"}
    needed, reason = needs_metadata_rebuild(recorded, _CURRENT)
    assert needed is True
    assert "panopticas" in reason.lower()
    assert "0.0.15" in reason and "0.0.16" in reason  # old -> new for the audit log


def test_scc_bump_rebuilds():
    recorded = {**_CURRENT, "scc_version": "3.6.0"}
    needed, reason = needs_metadata_rebuild(recorded, _CURRENT)
    assert needed is True
    assert "scc" in reason.lower()


def test_versions_compared_as_opaque_strings():
    # Pre-release / suffixed / non-numeric versions are handled by string
    # equality — no semver parsing. A change to/from a suffix rebuilds...
    cur = {"hash": "h", "panopticas_version": "0.0.16-alpha", "scc_version": "3.7.0"}
    rec = {"hash": "h", "panopticas_version": "0.0.16", "scc_version": "3.7.0"}
    needed, reason = needs_metadata_rebuild(rec, cur)
    assert needed is True
    assert "0.0.16-alpha" in reason

    # ...and identical suffixed strings are treated as unchanged.
    needed2, _ = needs_metadata_rebuild(dict(cur), cur)
    assert needed2 is False


# --- every reason, not only the first ---------------------------------------------------
#
# A rebuild can have several causes at once (HEAD moved after a panopticas upgrade).
# The reason is printed so a reader can see why a repo was rebuilt or skipped.

_OLD = {"hash": "aaaaaaa1111111", "panopticas_version": "0.0.19", "scc_version": "3.6.0"}
_NEW = {"hash": "bbbbbbb2222222", "panopticas_version": "0.0.24", "scc_version": "3.7.0"}


def test_every_reason_is_listed_when_all_three_changed():
    needed, reason = needs_metadata_rebuild(_OLD, _NEW)
    assert needed is True
    assert "HEAD changed (aaaaaaa -> bbbbbbb)" in reason
    assert "panopticas version changed (0.0.19 -> 0.0.24)" in reason
    assert "scc version changed (3.6.0 -> 3.7.0)" in reason


def test_only_the_reasons_that_apply_are_listed():
    needed, reason = needs_metadata_rebuild({**_NEW, "panopticas_version": "0.0.19"}, _NEW)
    assert needed is True
    assert "panopticas version changed (0.0.19 -> 0.0.24)" in reason
    assert "HEAD" not in reason and "scc" not in reason


def test_two_reasons_are_both_listed():
    needed, reason = needs_metadata_rebuild(
        {**_NEW, "hash": "ccccccc3333333", "scc_version": "3.6.0"}, _NEW)
    assert "HEAD changed" in reason and "scc version changed" in reason
    assert "panopticas" not in reason


def test_the_skip_reason_says_what_matched():
    needed, reason = needs_metadata_rebuild(dict(_NEW), _NEW)
    assert needed is False
    assert "bbbbbbb" in reason and "0.0.24" in reason and "3.7.0" in reason
    assert "unchanged" in reason


def test_a_repo_never_recorded_says_so_alone():
    # With nothing recorded every field differs; one line says why, not three.
    needed, reason = needs_metadata_rebuild(
        {"hash": None, "panopticas_version": None, "scc_version": None}, _NEW)
    assert needed is True
    assert reason == "no prior file_metadata sync recorded"


def test_force_is_named_as_the_reason():
    needed, reason = needs_metadata_rebuild(dict(_NEW), _NEW, force=True)
    assert needed is True
    assert reason == "force requested"
