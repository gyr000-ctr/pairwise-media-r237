
"""滑窗事件构造（按种子生成；验收侧另有未公开的畸形与截断构造）。

一个事件是 (窗口编号, 事件编号, 取值)：窗口编号只增不减；窗口内事件编号取 0..1023；
同一窗口内的事件编号重复表示上游重放。
"""
import os
import random

CAP = 512
PUBLIC = ("full", "sparse", "single", "mixed", "replay", "numeric",
          "bulk", "big", "empty")

if os.sys.byteorder != "little":
    raise RuntimeError("本机不是小端")


def _window(win, count, seed=0):
    rnd = random.Random(seed * 1000 + win)
    seqs = list(range(count))
    rnd.shuffle(seqs)
    return [(win, q, rnd.gauss(0.0, 1.0)) for q in seqs]


def events(case="full", seed=7, nwin=None):
    """返回事件列表。"""
    rnd = random.Random(seed)
    if case == "empty":
        return []
    if case == "single":
        return [(k, 0, rnd.uniform(-1.0, 1.0)) for k in range(120)]
    if case == "sparse":
        out = []
        sizes = (3, 5, 9, 1)
        for k in range(40):
            cnt = sizes[k % 4]
            seqs = list(range(cnt))
            rnd.shuffle(seqs)
            out.extend((k, q, rnd.uniform(-5.0, 5.0)) for q in seqs)
        return out
    if case == "mixed":
        out = []
        sizes = (1, 2, 7, 64, CAP, 33)
        for k, cnt in enumerate(sizes):
            seqs = list(range(cnt))
            rnd.shuffle(seqs)
            out.extend((k, q, rnd.gauss(0.0, 1.0)) for q in seqs)
        return out
    if case == "numeric":
        vals = (1e150, -1e150, 5e149, 1e16, 1.0, -1e16, 5e-324, -5e-324, 1e-300, 0.0)
        out = []
        for k in range(4):
            for i, v in enumerate(vals):
                out.append((k, i, v))
        return out
    if case == "replay":
        out = []
        for k in range(6):
            base = [(k, q, rnd.uniform(-2.0, 2.0)) for q in range(64)]
            out.extend(base)
            out.extend(base[:32])
            out.extend(base[16:24])
        return out
    if case == "full":
        return [ev for k in range(nwin or 8) for ev in _window(k, CAP, 3)]
    if case in ("bulk", "big"):
        count = nwin or (32 if case == "bulk" else 1024)
        return [ev for k in range(count) for ev in _window(k, CAP, 4)]
    raise ValueError(case)


def gen_events(nwin, seed=5):
    """一次性产出（大档位用，避免一次铺满内存）。"""
    for k in range(nwin):
        for ev in _window(k, CAP, seed):
            yield ev
