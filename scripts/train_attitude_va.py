"""态度 BIO v2：entity 极性 + opinion 词，一次前向全出。

和 train_attitude_bio.py 的区别只有一个：标签多一套 OPI。
`train_attitude_bio.py` 只标 entity 的极性，opinion 要另外再跑一次模型（或规则）。
这里把「哪个词在评价」和「评价是什么极性」放在同一条标注里 ——
DimASTE 口径的 `(A, O, VA)` 三元组，其中 VA 我已经证伪（valence 与 polarity 完全共线），
只剩 `(A, O)` 这对真正有增量的。

重叠处理：opinion 与 entity 位置重叠时 **entity 优先**。
实测重叠 9.3%（424/4,560），且重叠的那批 opinion 多半是 entity 的子串
（`跨境电商风口陷阱` 的 opinion 是 `陷阱`），标成 entity 已经覆盖了它。
"""
from __future__ import annotations

import json
import os
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np                                          # noqa: E402
import torch                                                # noqa: E402
from torch.utils.data import DataLoader, Dataset            # noqa: E402
from transformers import (AutoModelForTokenClassification,  # noqa: E402
                          AutoTokenizer)

MODEL = os.environ.get("ATT_MODEL_BASE", "hfl/chinese-roberta-wwm-ext")
OUT_DIR = os.environ.get("ATTVA_OUT", "models/attitude_va")
DATA = os.environ.get("ATT_DATA", "data/attitude/labels_va.jsonl")
MAX_LEN = int(os.environ.get("MAX_LEN", "192"))
EPOCHS = int(os.environ.get("EPOCHS", "3"))
BATCH = int(os.environ.get("BATCH", "8"))
LR = float(os.environ.get("LR", "3e-5"))
VAL_FRAC = float(os.environ.get("VAL_FRAC", "0.1"))
SEED = int(os.environ.get("SEED", "20261121"))

# 标签顺序不能动 —— 存下来的权重按这个索引解
LABELS = ["O", "B-POS", "I-POS", "B-NEG", "I-NEG", "B-OPI", "I-OPI"]
L2I = {l: i for i, l in enumerate(LABELS)}
DEVICE = "cuda" if torch.cuda.is_available() else "cpu"


def load(path: str = DATA) -> list[dict]:
    rows = []
    with open(path, "rb") as f:
        for raw in f:
            try:
                d = json.loads(raw.decode("utf-8").strip() or "{}")
            except (json.JSONDecodeError, UnicodeDecodeError):
                continue
            if d.get("text") and d.get("items") is not None:
                rows.append(d)
    return rows


def _spans(r: dict) -> list[tuple[int, int, int]]:
    """(start, end, 标签组) —— 组 0=O 不用，1=POS 2=NEG 3=OPI。"""
    t = r["text"]
    ent: list[tuple[int, int, int]] = []
    opi: list[tuple[int, int, int]] = []
    for it in r.get("items") or []:
        e = (it.get("entity") or "").strip()
        p = it.get("polarity") or ""
        if e and p in ("pos", "neg"):
            i = t.find(e)
            if i >= 0:
                ent.append((i, i + len(e), 1 if p == "pos" else 2))
    for it in r.get("items") or []:
        o = (it.get("opinion") or "").strip()
        if not o or len(o) > 12:
            continue
        i = t.find(o)
        if i < 0:
            continue
        # entity 优先：与任何 entity span 重叠就丢
        if any(i < b and a < i + len(o) for a, b, _ in ent):
            continue
        opi.append((i, i + len(o), 3))
    return ent + opi


def align(r: dict, tok, max_len: int = MAX_LEN) -> dict | None:
    """字符级 span → token 级标签。跨词边界的 span 丢弃，不硬对齐。"""
    t = r["text"]
    enc = tok(t, truncation=True, max_length=max_len, padding="max_length",
              return_offsets_mapping=True, return_tensors=None)
    offs = enc["offset_mapping"]
    tags = [L2I["O"]] * len(offs)
    spans = sorted(_spans(r), key=lambda x: (x[0], -(x[1] - x[0])))
    for a, b, g in spans:
        head = "B-OPI" if g == 3 else ("B-POS" if g == 1 else "B-NEG")
        body = "I-OPI" if g == 3 else ("I-POS" if g == 1 else "I-NEG")
        idx = [k for k, (s, e) in enumerate(offs) if e > s and s < b and e > a]
        if not idx:
            continue
        if idx[0] == 0:                  # [CLS]
            continue
        # 只要有一个 token 越出 span 就丢（分词把字切开了，硬标会教错）
        if offs[idx[0]][0] < a or offs[idx[-1]][1] > b:
            continue
        if any(tags[k] != L2I["O"] for k in idx):
            continue
        tags[idx[0]] = L2I[head]
        for k in idx[1:]:
            tags[k] = L2I[body]
    enc.pop("offset_mapping", None)
    enc["labels"] = tags
    return enc


class DS(Dataset):
    def __init__(self, rows: list[dict]):
        self.rows = rows

    def __len__(self) -> int:
        return len(self.rows)

    def __getitem__(self, i: int) -> dict:
        return self.rows[i]


def build(rows: list[dict], tok) -> list[dict]:
    out = []
    for r in rows:
        e = align(r, tok)
        if e is not None:
            out.append(e)
    return out


def _share(r: dict) -> int:
    """负向密集帖 —— 供 NEG_REPEAT 用。"""
    return sum(1 for it in r.get("items") or [] if it.get("polarity") == "neg")


def decodes(logits: np.ndarray, offs_mask: np.ndarray) -> list[list[str]]:
    ids = logits.argmax(-1)
    out = []
    for row, m in zip(ids, offs_mask):
        out.append([LABELS[i] for i, keep in zip(row, m) if keep])
    return out


def spans_of(tags: list[str], prefix: str) -> list[tuple[int, int]]:
    """从标签序列还原 span 下标。孤立的 I-X 当 B-X（模型偶尔这样，丢掉会漏）。"""
    out, cur = [], None
    for i, t in enumerate(tags):
        if t == f"B-{prefix}":
            if cur:
                out.append(tuple(cur))
            cur = [i, i]
        elif t == f"I-{prefix}":
            if cur:
                cur[1] = i
            else:
                cur = [i, i]
        else:
            if cur:
                out.append(tuple(cur))
                cur = None
    if cur:
        out.append(tuple(cur))
    return out


def evaluate(model, tok, rows: list[dict], bs: int = 16, verbose: bool = True) -> dict:
    model.eval()
    tp = fp = fn = 0
    ptp = pfp = pfn = 0
    n_ent = n_opi = 0
    with torch.no_grad():
        for i in range(0, len(rows), bs):
            batch = rows[i:i + bs]
            ids = torch.tensor([b["input_ids"] for b in batch]).to(DEVICE)
            am = torch.tensor([b["attention_mask"] for b in batch]).to(DEVICE)
            logits = model(input_ids=ids, attention_mask=am).logits.cpu().numpy()
            tags_all = decodes(logits, np.array([[x > 0 for x in b["attention_mask"]]
                                                 for b in batch]))
            for b, tags in zip(batch, tags_all):
                pred_ent = spans_of(tags, "POS") + spans_of(tags, "NEG")
                pred_opi = spans_of(tags, "OPI")
                gold_e = [(x[0], x[1]) for x in b["gold_ent"]]
                gold_o = [(x[0], x[1]) for x in b["gold_opi"]]
                n_ent += len(gold_e)
                n_opi += len(gold_o)

                def _pair(p, g):
                    hit = set(p) & set(g)
                    return len(hit), len(set(p) - hit), len(set(g) - hit)

                a1, a2, a3 = _pair(pred_ent, gold_e)
                tp += a1; fp += a2; fn += a3
                b1, b2, b3 = _pair(pred_opi, gold_o)
                ptp += b1; pfp += b2; pfn += b3

    def prf(t, p, f):
        P = t / max(t + p, 1)
        R = t / max(t + f, 1)
        return P, R, (2 * P * R / max(P + R, 1e-9) if P + R else 0.0)

    P, R, F = prf(tp, fp, fn)
    pP, pR, pF = prf(ptp, pfp, pfn)
    if verbose:
        print(f"  entity  P {P:.1%} R {R:.1%} F1 {F:.1%}  (gold {n_ent})")
        print(f"  opinion P {pP:.1%} R {pR:.1%} F1 {pF:.1%}  (gold {n_opi})")
    return {"ent_P": P, "ent_R": R, "ent_F1": F,
            "opi_P": pP, "opi_R": pR, "opi_F1": pF}


def prepare(rows: list[dict], tok) -> list[dict]:
    """align + 把 gold span 也挂上去（evaluate 要用）。

    gold span 必须用 **token 下标** —— 和 `spans_of()` 输出的 pred 同一套坐标。
    第一版拿 `_spans()` 的字符下标去比 token 下标，两套坐标永远不可能相等，
    TP 恒为 0，F1 报 0.5%。loss 从 0.278 正常降到 0.104，只有评估是坏的。
    """
    out = []
    for r in rows:
        e = align(r, tok)
        if e is None:
            continue
        tags = [LABELS[t] for t in e["labels"]]
        e["gold_ent"] = spans_of(tags, "POS") + spans_of(tags, "NEG")
        e["gold_opi"] = spans_of(tags, "OPI")
        out.append(e)
    return out


def main() -> None:
    os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
    rows = load()
    rng = random.Random(SEED)
    rng.shuffle(rows)
    n_val = max(50, int(len(rows) * VAL_FRAC))
    va_rows, tr_rows = rows[:n_val], rows[n_val:]

    NEG_REPEAT = int(os.environ.get("NEG_REPEAT", "0"))
    if NEG_REPEAT > 1:
        dense = [r for r in tr_rows if _share(r) >= 2]
        extra = min(NEG_REPEAT, 2) - 1
        if extra > 0:
            tr_rows = tr_rows + dense * extra
            rng.shuffle(tr_rows)
            print(f"负向密集帖 {len(dense)} × {extra} → 训练集 {len(tr_rows)}")

    tok = AutoTokenizer.from_pretrained(MODEL)
    tr = prepare(tr_rows, tok)
    va = prepare(va_rows, tok)
    print(f"数据 {len(rows)} 条 · 训练 {len(tr)} · 验证 {len(va)}")
    n_pos = sum(1 for x in tr for t in x["labels"] if LABELS[t] in ("B-POS", "I-POS"))
    n_neg = sum(1 for x in tr for t in x["labels"] if LABELS[t] in ("B-NEG", "I-NEG"))
    n_opi = sum(1 for x in tr for t in x["labels"] if LABELS[t] in ("B-OPI", "I-OPI"))
    print(f"标签 OPI {n_opi} · POS {n_pos} · NEG {n_neg}")

    # 类别权重：OPI 数量通常比 POS 少，给一点补偿但不夸张
    w = torch.tensor([1.0, 1.0, 1.0, 1.0, 1.0, 1.5, 1.5]).to(DEVICE)

    model = AutoModelForTokenClassification.from_pretrained(
        MODEL, num_labels=len(LABELS)).to(DEVICE)
    opt = torch.optim.AdamW(model.parameters(), lr=LR)
    lossf = torch.nn.CrossEntropyLoss(weight=w, ignore_index=-100)

    dl = DataLoader(DS(tr), batch_size=BATCH, shuffle=True,
                    collate_fn=lambda xs: {
                        "input_ids": torch.tensor([x["input_ids"] for x in xs]),
                        "attention_mask": torch.tensor([x["attention_mask"] for x in xs]),
                        "labels": torch.tensor([x["labels"] for x in xs]),
                    })

    Path(OUT_DIR).mkdir(parents=True, exist_ok=True)
    best = -1.0
    for ep in range(1, EPOCHS + 1):
        model.train()
        tot = n = 0
        for bi, b in enumerate(dl, 1):
            b = {k: v.to(DEVICE) for k, v in b.items()}
            out = model(**b)
            loss = out.loss if out.loss is not None else lossf(
                out.logits.view(-1, len(LABELS)), b["labels"].view(-1))
            opt.zero_grad()
            loss.backward()
            opt.step()
            tot += loss.item()
            n += 1
            if bi % 200 == 0:
                print(f"  ep{ep} {bi}/{len(dl)} loss {tot / n:.4f}")
        print(f"ep{ep} loss {tot / max(n, 1):.4f}")
        m = evaluate(model, tok, va)
        score = (m["ent_F1"] + m["opi_F1"]) / 2          # 两个都要，取平均
        if score > best:
            best = score
            model.save_pretrained(OUT_DIR)
            tok.save_pretrained(OUT_DIR)
            print(f"  ↑ 保存（entity {m['ent_F1']:.1%} + opinion {m['opi_F1']:.1%} → {score:.1%}）")
    print(f"最好 {best:.1%}")


if __name__ == "__main__":
    main()
