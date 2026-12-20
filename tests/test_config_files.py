"""配置文件是 monitor / fetch_experts 的唯一来源，而不是注释里的摆设。"""

from pathlib import Path

import yaml


def test_monitor_config_is_loaded_and_matches_dogwhistle_groups():
    from scripts import monitor
    from src import dogwhistle

    raw = yaml.safe_load(monitor.MONITOR_CONFIG.read_text(encoding="utf-8")) or {}
    assert monitor.MODULES == tuple(raw["modules"])
    assert monitor.DEFAULT_TOPICS == raw["default_topics"]
    assert monitor.TOPIC_KEYWORDS == raw["topic_keywords"]
    for topic in ("精日", "美分"):
        assert topic in monitor.DEFAULT_TOPICS
        assert monitor.TOPIC_KEYWORDS[topic] == list(dogwhistle.GROUPS[topic]["main"])
    assert monitor.keywords_of("精日") == list(dogwhistle.GROUPS["精日"]["main"])
    assert monitor.keywords_of("美分") == list(dogwhistle.GROUPS["美分"]["main"])


def test_fetch_experts_urls_come_from_config():
    from scripts import fetch_experts as FE

    raw = yaml.safe_load(FE.ENDPOINTS_FILE.read_text(encoding="utf-8")) or {}
    assert FE.ENDPOINTS["weibo"] == raw["weibo"]
    assert FE.USER_SEARCH["url"] == raw["weibo"]["user_search"]["url"]
    assert FE.PROFILE_INFO["url"] == raw["weibo"]["profile_info"]["url"]
    src = Path(FE.__file__).read_text(encoding="utf-8")
    assert "https://" not in src


def test_fetch_experts_functions_use_configured_endpoints():
    from scripts import fetch_experts as FE

    class _Sess:
        def __init__(self):
            self.calls = []

        def get_json(self, url, params=None, referer=None):
            self.calls.append((url, params, referer))
            if "containerid" in (params or {}):
                return {"data": {"cards": [{"card_group": [
                    {"user": {"id": "42", "screen_name": "丁香医生"}}]}]}}
            return {"data": {"user": {"id": "42", "screen_name": "丁香医生"}}}

    class _Client:
        def __init__(self):
            self.s = _Sess()

    client = _Client()
    assert FE.uid_of_user(client, "丁香医生") == "42"
    uid_url, uid_params, uid_ref = client.s.calls[0]
    assert uid_url == FE.USER_SEARCH["url"]
    assert uid_params["containerid"] == "100103type=3&q=丁香医生"
    assert uid_ref == FE.USER_SEARCH["referer"]

    info = FE.info_of(client, "42")
    assert info["id"] == "42"
    info_url, info_params, info_ref = client.s.calls[1]
    assert info_url == FE.PROFILE_INFO["url"]
    assert info_params == {"uid": "42"}
    assert info_ref == FE.PROFILE_INFO["referer"]
