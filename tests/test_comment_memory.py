"""评论重复记忆（`src/comment_gen.py` 的 `_remember` / `_near_dup` / `_pick_style`）。

为什么要有这个测试：2026-12-11 的事故是「连发三条都是照这么说开头」，
三条在平台上都没进前三页。判据是「开头重复」与「3-gram 重合」，两者都是
纯函数级行为，可以不调模型、不碰库地验。

注意：状态文件默认是 `data/.comment_styles.json`（真数据），测试里必须重定向
到 tmp 目录，否则会把真实记忆写脏。
"""
import json
import os
import tempfile

from src import comment_gen as CG


class _TmpState:
    def __enter__(self):
        self.dir = tempfile.TemporaryDirectory()
        self.old = CG._STATE
        self.old_env = os.environ.get("COMMENT_MEMORY")
        os.environ["COMMENT_MEMORY"] = "1"      # 其他测试会把它设为 0
        CG._STATE = os.path.join(self.dir.name, ".comment_styles.json")
        return CG

    def __exit__(self, *a):
        CG._STATE = self.old
        if self.old_env is None:
            os.environ.pop("COMMENT_MEMORY", None)
        else:
            os.environ["COMMENT_MEMORY"] = self.old_env
        self.dir.cleanup()
        return False


def test_same_opening_is_dup():
    with _TmpState():
        CG._remember("s1", "那照这么说以后都别拍热门了呗")
        why = CG._near_dup("那照这么说以后都看冷门得了")
        assert why and "开头" in why, why


def test_near_duplicate_is_dup():
    # 开头不同（否则先命中「开头重复」那条规则），但主体几乎一样
    with _TmpState():
        CG._remember("s1", "女主背锅这事我真不同意")
        why = CG._near_dup("我真不同意女主背锅这事")
        assert why and "太像" in why, why


def test_fresh_comment_passes():
    with _TmpState():
        CG._remember("s1", "那照这么说以后都别拍热门了呗")
        assert CG._near_dup("这句话里的数字对不上吧") is None


def test_pick_style_avoids_recent():
    with _TmpState():
        styles = CG._styles_for("chuanzi")
        assert len(styles) > 4
        # 把前三个都记成「刚用过」，下一句不许再挑这三个
        for s in styles[:3]:
            CG._remember(s, "")
        picked = {CG._pick_style("chuanzi") for _ in range(40)}
        assert not (picked & set(styles[:3])), picked


def test_state_file_holds_both_lists():
    with _TmpState():
        CG._remember("s1", "第一条")
        CG._remember("s2", "第二条")
        d = json.load(open(CG._STATE, encoding="utf-8"))
        assert d["styles"][-2:] == ["s1", "s2"], d
        assert d["texts"][-2:] == ["第一条", "第二条"], d


def test_fallback_pool_does_not_repeat_immediately():
    with _TmpState():
        got = [CG.fallback_pool_only() for _ in range(5)]
        assert len(set(got)) == 5, got       # 池子正好 5 句，一轮内不该重复
        again = CG.fallback_pool_only()      # 全用过了 → 允许重来
        assert again in got, again


def test_seeds_from_sent_history():
    """状态文件不存在时，用已发出的台账当种子（别把昨天说过的话再说一遍）。"""
    with _TmpState() as C:
        hist = os.path.join(os.path.dirname(C._STATE), "commented.jsonl")
        with open(hist, "w", encoding="utf-8") as f:
            f.write(json.dumps({"content": "那照这么说以后都别拍热门了呗"},
                               ensure_ascii=False) + "\n")
            f.write(json.dumps({"content": ""}, ensure_ascii=False) + "\n")
        d = C._load_state()
        assert d.get("texts") == ["那照这么说以后都别拍热门了呗"], d
        why = C._near_dup("那照这么说还拍啥热门")
        assert why and "开头" in why, why
