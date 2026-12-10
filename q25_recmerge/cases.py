
"""变长记录块构造（按种子生成；验收侧另有未公开的畸形与截断构造）。

记录布局：版本字节（1 或 2）、键 u16 小端、记录编号 u16 小端、取值个数 u16 小端，
随后是取值区；版本 1 的取值区是 4 字节单精度，版本 2 是 8 字节双精度。
多条记录首尾相接，最后不足一条记录的尾部字节是残记录。
"""
import array
import os
import random
import struct

KEYS = 1024
MAXVALS = 1024
PUBLIC = ("one", "fixed", "var", "zeroval", "mixed", "replay", "cancel",
          "subnormal", "huge", "over", "bulk", "big", "empty")

if os.sys.byteorder != "little":
    raise RuntimeError("本机不是小端")

_HDR = struct.Struct("<BHHH")


def record(ver, key, seq, vals, tail=b""):
    if ver == 1:
        body = struct.pack("<%df" % len(vals), *[float(v) for v in vals])
    else:
        body = array.array("d", [float(v) for v in vals]).tobytes()
    return _HDR.pack(ver, key, seq, len(vals)) + body + bytes(tail)


def stream(case="var", seed=7, nrec=None):
    """返回 (字节串, 记录条数, 取值总数)。"""
    rnd = random.Random(seed)
    if case == "empty":
        return b"", 0, 0
    if case == "one":
        return record(2, 5, 1, [rnd.gauss(0.0, 1.0) for _ in range(100)]), 1, 100
    if case == "fixed":
        parts = [record(2, k % KEYS, k, [rnd.gauss(0.0, 1.0) for _ in range(32)])
                 for k in range(40)]
        return b"".join(parts), 40, 40 * 32
    if case == "var":
        sizes = (0, 1, 3, 17, 64, 300, 1024)
        parts = [record(2, k % KEYS, k, [rnd.uniform(-2.0, 2.0) for _ in range(sizes[k % 7])])
                 for k in range(28)]
        return b"".join(parts), 28, sum(sizes[k % 7] for k in range(28))
    if case == "zeroval":
        parts = [record(2, k, k, []) for k in range(12)]
        return b"".join(parts), 12, 0
    if case == "mixed":
        parts = []
        for k in range(24):
            ver = 1 if k % 2 else 2
            cnt = (k % 5) * 7
            vals = [rnd.uniform(-1.0, 1.0) for _ in range(cnt)]
            parts.append(record(ver, k % KEYS, k, vals))
        return b"".join(parts), 24, sum(((k % 5) * 7) for k in range(24))
    if case == "replay":
        parts = [record(2, k % KEYS, k, [rnd.gauss(0.0, 1.0) for _ in range(11)])
                 for k in range(20)]
        out = list(parts)
        for k in (3, 7, 11, 15, 19):
            out.append(parts[k])
        rnd.shuffle(out)
        return b"".join(out), len(out), len(out) * 11
    if case == "cancel":
        parts = [record(2, 0, 0, [1e16, 1.0, -1e16]),
                 record(2, 1, 1, [3.0, 1e16, -1e16, 1e-16]),
                 record(1, 2, 2, [1.0, -1.0, 2.5]),
                 record(2, 3, 3, [1e16, -1e16, 2.0])]
        return b"".join(parts), 4, 13
    if case == "subnormal":
        parts = [record(2, 0, 0, [5e-324, -5e-324, 1e-322]),
                 record(2, 1, 1, [-3e-323, 5e-324])]
        return b"".join(parts), 2, 5
    if case == "huge":
        parts = [record(2, 0, 0, [1e150, -1e150, 5e149]),
                 record(2, 1, 1, [-5e149, 1e150, -1e150]),
                 record(2, 2, 2, [3e149, -1e149])]
        return b"".join(parts), 3, 8
    if case == "over":
        parts = [record(2, 0, 0, [1e308, 1e308, -1e308, 7.5]),
                 record(2, 1, 1, [1e308, -1e308])]
        return b"".join(parts), 2, 6
    if case in ("bulk", "big"):
        count = nrec or (128 if case == "bulk" else 1024)
        parts = [record(2, k % KEYS, k % 65536,
                        [rnd.gauss(0.0, 1.0) for _ in range(256)])
                 for k in range(count)]
        return b"".join(parts), count, count * 256
    raise ValueError(case)


def gen_records(count, per=128, seed=5):
    """按记录顺序产出字节片段（大档位用）。"""
    rnd = random.Random(seed)
    for k in range(count):
        yield record(2, k % KEYS, k % 65536,
                     [rnd.gauss(0.0, 1.0) for _ in range(per)])
