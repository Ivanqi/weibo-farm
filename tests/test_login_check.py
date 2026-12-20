from types import SimpleNamespace

from scripts.login_check import check_search, wanted


def test_wanted_skips_passive_keeper_and_keeps_active_accounts():
    keeper = SimpleNamespace(crawl=False, no_comment=True)
    collector = SimpleNamespace(crawl=True, no_comment=False)
    commenter = SimpleNamespace(crawl=False, no_comment=False)
    assert not wanted(keeper)
    assert wanted(collector)
    assert wanted(commenter)
    assert wanted(keeper, include_all=True)


def test_check_search_detects_ok_empty_and_exception():
    class Ok:
        def search(self, keyword, page=1, sort="hot"):
            return [{"mid": "1"}, {"mid": "2"}]

    class Empty:
        def search(self, keyword, page=1, sort="hot"):
            return []

    class Broken:
        def search(self, keyword, page=1, sort="hot"):
            raise RuntimeError("search blocked")

    assert check_search(Ok()) == (True, 2, "")
    ok, n, err = check_search(Empty())
    assert (ok, n) == (False, 0) and "0 条" in err
    ok, n, err = check_search(Broken())
    assert (ok, n) == (False, 0) and "search blocked" in err
