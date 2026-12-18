from types import SimpleNamespace

from scripts.login_check import wanted


def test_wanted_skips_passive_keeper_and_keeps_active_accounts():
    keeper = SimpleNamespace(crawl=False, no_comment=True)
    collector = SimpleNamespace(crawl=True, no_comment=False)
    commenter = SimpleNamespace(crawl=False, no_comment=False)
    assert not wanted(keeper)
    assert wanted(collector)
    assert wanted(commenter)
    assert wanted(keeper, include_all=True)
