
"""帧流构造（按种子生成；验收侧另有未公开的畸形与截断构造）。

帧布局：版本字节 v 属于 {1,2,3}；随后是来源编号，宽度按版本取 1/2/4 字节小端；
随后载荷长度 u16 小端（8..2048）；随后载荷的 crc32（u32 小端）；
最后是载荷，载荷前 8 字节为本机小端双精度取值。
"""
import random
import struct
import zlib

WIDTH = {1: 1, 2: 2, 3: 4}
PUBLIC = ("v1", "v2", "v3", "mixed", "wide", "long", "numeric", "tiny",
          "bulk", "huge", "empty")


def frame(ver, src=0, value=0.0, tail=b"", crc=None):
    """按布局拼一帧；crc 给定时覆盖真实校验和（用于畸形构造）。"""
    w = WIDTH[ver]
    payload = struct.pack("<d", value) + bytes(tail)
    c = (zlib.crc32(payload) & 0xFFFFFFFF) if crc is None else crc
    return (bytes([ver]) + int(src).to_bytes(w, "little")
            + struct.pack("<H", len(payload)) + struct.pack("<I", c) + payload)


def stream(case="mixed", seed=7):
    """返回 (字节串, 事件列表 [(版本, 来源编号, 取值), ...])。"""
    rnd = random.Random(seed)
    if case == "empty":
        return b"", []
    ev = []
    parts = []
    if case == "tiny":
        for i in range(3):
            ver = (1, 2, 3)[i]
            ev.append((ver, i + 1, 1.5 - i))
            parts.append(frame(ver, i + 1, 1.5 - i))
    elif case == "numeric":
        vals = (1e150, -1e150, 5e149, 1e16, 1.0, -1e16, 5e-324, -5e-324, 1e-300)
        for i, v in enumerate(vals):
            ver = (1, 2, 3)[i % 3]
            ev.append((ver, i, v))
            parts.append(frame(ver, i, v))
    elif case in ("v1", "v2", "v3"):
        ver = {"v1": 1, "v2": 2, "v3": 3}[case]
        for i in range(40):
            v = rnd.gauss(0.0, 1.0)
            tail = bytes([(i + j) & 0xFF for j in range(i % 17)])
            ev.append((ver, i & 0xFF, v))
            parts.append(frame(ver, i & 0xFF, v, tail))
    elif case == "mixed":
        for i in range(36):
            ver = (1, 2, 3, 2)[i % 4]
            v = rnd.uniform(-2.0, 2.0)
            src = (i * 7 + 3) & 0xFF
            tail = bytes([(i * 5 + j) & 0xFF for j in range((i * 3) % 40)])
            ev.append((ver, src, v))
            parts.append(frame(ver, src, v, tail))
    elif case == "wide":
        for i in range(24):
            ver = (1, 3, 2)[i % 3]
            v = rnd.uniform(-3.0, 3.0)
            ev.append((ver, i & 0xFF, v))
            parts.append(frame(ver, i & 0xFF, v, bytes(2040)))
    elif case == "long":
        for i in range(64):
            ver = (1, 2, 3)[i % 3]
            v = rnd.gauss(0.0, 1.0)
            ev.append((ver, i & 0xFF, v))
            parts.append(frame(ver, i & 0xFF, v, bytes(1000 + (i % 24))))
    elif case == "bulk":
        for i in range(120):
            v = 0.25 + (i % 5)
            ev.append((1, i & 0xFF, v))
            parts.append(frame(1, i & 0xFF, v, bytes(1000)))
    elif case == "huge":
        for i in range(1024):
            v = rnd.gauss(0.0, 1.0)
            ev.append((1, i & 0xFF, v))
            parts.append(frame(1, i & 0xFF, v, bytes(504)))
    else:
        raise ValueError(case)
    return b"".join(parts), ev


def split(data, mode="whole", seed=7, k=2):
    """把字节串切成片段列表：whole / byte / pairs / random。"""
    n = len(data)
    if mode == "whole":
        return [data]
    if mode == "byte":
        return [data[i:i + 1] for i in range(n)] or [b""]
    if mode == "pairs":
        return [data[i:i + 2] for i in range(0, n, 2)] or [b""]
    if mode == "random":
        rnd = random.Random(seed)
        cuts = sorted(rnd.sample(range(1, n), min(k, max(n - 1, 0)))) if n > 1 else []
        out = []
        prev = 0
        for c in cuts:
            out.append(data[prev:c])
            prev = c
        out.append(data[prev:])
        return out
    raise ValueError(mode)
