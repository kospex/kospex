"""When /osi/ lists the individual files itself."""
import kospex_web as KospexWeb


def test_a_single_repository_always_lists_its_files():
    assert KospexWeb.osi_lists_files("github.com~acme~app", 100000)


def test_a_wider_scope_lists_files_up_to_the_limit():
    limit = KospexWeb.OSI_FILES_LISTED_MAX
    assert KospexWeb.osi_lists_files(None, limit)
    assert not KospexWeb.osi_lists_files(None, limit + 1)


def test_the_limit_can_be_overridden():
    assert not KospexWeb.osi_lists_files(None, 11, limit=10)
    assert KospexWeb.osi_lists_files(None, 10, limit=10)
