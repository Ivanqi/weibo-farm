import tempfile
from pathlib import Path

import yaml

from scripts import hot_claim_watch as HW


def test_load_default_config_valid():
    cfg = HW.load_config()
    assert cfg["interval_s"] == 900.0
    assert cfg["since_hours"] == 24.0
    assert cfg["top"] == 12
    assert cfg["write"] is True
    assert cfg["stop_file"] == "data/.hotclaim_stop"


def test_load_config_rejects_bad_value():
    raw = yaml.safe_load(HW.CFG_PATH.read_text(encoding="utf-8"))
    raw["top"] = 0
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "bad.yaml"
        p.write_text(yaml.safe_dump(raw, allow_unicode=True), encoding="utf-8")
        try:
            HW.load_config(p)
        except ValueError as e:
            assert "top 超出范围" in str(e)
        else:
            raise AssertionError("top=0 应报错")


def test_load_config_rejects_wrong_write_type():
    raw = yaml.safe_load(HW.CFG_PATH.read_text(encoding="utf-8"))
    raw["write"] = "yes"
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "bad.yaml"
        p.write_text(yaml.safe_dump(raw, allow_unicode=True), encoding="utf-8")
        try:
            HW.load_config(p)
        except ValueError as e:
            assert "write" in str(e)
        else:
            raise AssertionError("write 非布尔应报错")


def test_safe_slug_keeps_unicode_and_trims():
    assert HW.safe_slug("36岁文科状元 被妈妈催婚?") == "36岁文科状元_被妈妈催婚"
    assert HW.safe_slug("   ") == "hot_word"
