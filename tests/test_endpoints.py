"""端点配置（R64）：唯一来源 config/endpoints.yaml，运行时代码不写 URL。"""

from pathlib import Path


def test_endpoints_file_is_loaded_and_formats_templates():
    from src.endpoints import E, ENDPOINTS_FILE, load

    assert ENDPOINTS_FILE.exists()
    raw = load()
    assert raw["base"]["m"].startswith("http")
    assert E.base.m == raw["base"]["m"]
    assert E.api.m_container_get.endswith("/api/container/getIndex")
    assert E.schemes.https == "https://"
    assert E.fmt("templates.detail_m", mid="123") == E.base.m + "/detail/123"
    assert E.templates.user_w.format(uid="42") == E.base.w + "/u/42"


def test_endpoints_missing_key_fails_loudly():
    from src.endpoints import E

    try:
        E.api.definitely_missing
    except AttributeError as e:
        assert "config/endpoints.yaml" in str(e)
    else:
        raise AssertionError("缺键应该报错")

    try:
        E.get("base.definitely_missing")
    except KeyError as e:
        assert "base.definitely_missing" in str(e)
    else:
        raise AssertionError("get 缺键应该报错")


def test_runtime_code_has_no_hardcoded_urls():
    from scripts import url_audit

    hits = url_audit.scan()
    assert hits == {}, "运行时代码仍有 URL 字面量: " + ", ".join(
        f"{p.relative_to(url_audit.ROOT)}:{lines}" for p, lines in hits.items()
    )


def test_config_files_are_tracked_inputs():
    """端点配置与 monitor 配置一样是仓库文件，不靠运行时环境变量。"""
    root = Path(__file__).resolve().parents[1]
    gitignore = (root / ".gitignore").read_text(encoding="utf-8")
    assert "!config/endpoints.yaml" in gitignore
    assert (root / "config" / "endpoints.yaml").read_text(encoding="utf-8").count("weibo:") >= 1
