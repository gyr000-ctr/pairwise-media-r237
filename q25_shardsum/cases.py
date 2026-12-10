
"""分片构造（按种子生成；验收侧另有未公开的畸形与重放构造）。

一个分片是 (编号, 尺度, 取值字节串)：每 8 字节为本机小端双精度取值，允许零字节。
编号取 0..4095，尺度为正有限双精度。
"""
import array
import os
import random

IDS = 4096
MAXSH = 8192
PUBLIC = ("uniform", "scaled", "single", "many", "ragged", "replay",
          "cancel", "bleed", "subnormal", "huge", "over", "bulk", "big", "empty")

if os.sys.byteorder != "little":
    raise RuntimeError("本机不是小端")


def shard(sid, values, scale=1.0):
    return (sid, float(scale), array.array("d", values).tobytes())


def shards(case="uniform", seed=7, count=None):
    """返回 (分片列表, 取值总数)。"""
    rnd = random.Random(seed)
    if case == "empty":
        return [], 0
    if case == "single":
        return [shard(7, [3.5])], 1
    if case == "cancel":
        return [shard(0, [1e16, 1.0, -1e16]), shard(1, [3.0, 1e16, -1e16, 1e-16]),
                shard(2, [1e16, -1e16, 2.0])], 10
    if case == "bleed":
        out = []
        for k in range(64):
            out.append(shard(2 * k, [1e16, 1.0]))
            out.append(shard(2 * k + 1, [-1e16]))
        return out, 64 * 3
    if case == "subnormal":
        return [shard(0, [5e-324, -5e-324, 1e-322]), shard(1, [-3e-323, 5e-324])], 5
    if case == "huge":
        return [shard(0, [1e150, -1e150, 5e149], 1.0),
                shard(1, [-5e149, 1e150, -1e150], 0.5),
                shard(2, [3e149, -1e149], 2.0)], 8
    if case == "over":
        return [shard(0, [1e308, 1e308, -1e308, 7.5]),
                shard(1, [1e308, -1e308])], 6
    if case == "replay":
        base = [shard(k, [rnd.uniform(-2.0, 2.0) for _ in range(9)], 1.0)
                for k in range(20)]
        out = list(base)
        rnd.shuffle(base)
        out.extend(base[:12])
        return out, (20 + 12) * 9
    if case == "scaled":
        scales = (1.0, 0.5, 2.0, 0.25, 4.0, 0.125, 1.5, 0.75)
        out = [shard(k, [rnd.gauss(0.0, 1.0) for _ in range(512)], scales[k])
               for k in range(8)]
        return out, 8 * 512
    if case == "uniform":
        out = [shard(k, [rnd.gauss(0.0, 1.0) for _ in range(512)])
               for k in range(8)]
        return out, 8 * 512
    if case == "many":
        size = 2048
        out = [shard(k % IDS, [rnd.gauss(0.0, 1.0) for _ in range(8)])
               for k in range(size)]
        return out, size * 8
    if case == "ragged":
        sizes = (0, 1, 7, 64, 0, 513, 2, 4096)
        out = []
        for k, size in enumerate(sizes):
            out.append(shard(k, [rnd.uniform(-3.0, 3.0) for _ in range(size)]))
        return out, sum(sizes)
    if case in ("bulk", "big"):
        size = count or (64 if case == "bulk" else 1024)
        out = []
        for k in range(size):
            out.append(shard(k % IDS, [rnd.gauss(0.0, 1.0) for _ in range(512)]))
        return out, size * 512
    raise ValueError(case)


def gen_shards(nshards, seed=5):
    """一次性生成（大档位用，避免一次铺满内存）。"""
    rnd = random.Random(seed)
    for k in range(nshards):
        yield shard(k % IDS, [rnd.gauss(0.0, 1.0) for _ in range(512)])
