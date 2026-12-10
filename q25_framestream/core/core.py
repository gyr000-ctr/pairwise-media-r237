
"""帧流的流式解析（现象：按网络分片切开后事件时多时少，切点落在头部中间还会整段丢事件）。

帧布局见 cases.py 的模块说明。错误码：40001 版本字节不支持、40002 载荷长度超过 2048、
40003 取值为 NaN 或无穷（以上三类为致命型，终止当前流）；40004 载荷的 crc32 不符、
40005 载荷长度不足 8 字节（以上两类为跳过型，丢弃该帧后继续）。
同一帧命中多条时按 40001、40002、40005、40004、40003 的顺序取第一条。
输入结束时不足一帧的尾部字节直接丢弃，不报错。

实现要点：
- 全程零拷贝快速路径：无残帧时直接在调用方片段（memoryview）上下标推进，
  只有跨片的不完整帧才进入有界暂存区（单帧上限 7+4+2048 = 2059 字节），
  因而 4 MB 输入下新增峰值与暂存都远低于 4 KB。
- 每个 parse() 的累计量均为局部变量，调用结束即释放，同一实例可反复重放、
  并发调用互不影响；模块级计数器仅做跨调用统计并加锁。
- 求和逐字复刻只读参照的 Kahan 补偿求和，保证 value_sum 与参照位级一致。
"""

import struct
import threading
import zlib

# 版本字节 -> 来源编号宽度；下标 0 及 >=4 取 0，用于识别 40001。
_WIDTH = (0, 1, 2, 4)
_MAXPAY = 2048
_INF = float("inf")
_D = struct.Struct("<d")
_MASK32 = 0xFFFFFFFF

_STATS = {"bytes": 0, "staging": 0, "frames": 0}
_LOCK = threading.Lock()


def reset_stats():
    with _LOCK:
        _STATS["bytes"] = 0
        _STATS["staging"] = 0
        _STATS["frames"] = 0


def stats():
    """返回本模块计数器：已消费字节数、暂存区峰值字节数、已提交帧数。"""
    with _LOCK:
        return dict(_STATS)


def parse(chunks):
    """chunks: 可迭代的字节片段（任意切分，每片可为空）。

    返回 {"n", "skipped", "by_ver", "crc_xor", "value_sum"}：已提交帧数、
    跳过帧数、三个版本各自的帧数、已提交帧校验和的异或、已提交取值之和。
    """
    # ---- 本次调用的局部状态：返回后即释放，实例可反复重放、并发互不干扰 ----
    n = 0
    skipped = 0
    c1 = c2 = c3 = 0
    digest = 0
    total = 0.0
    comp = 0.0
    consumed = 0
    stage_peak = 0

    # 暂存区仅承载“跨片的不完整帧”，长度恒 <= 单帧上限（2059 字节）。
    staging = bytearray()

    def process(buf, off):
        """从 buf[off:] 起尽量多地处理整帧，返回停止时的下标。

        致命型错误在此直接抛 ValueError；buf 既可能是 memoryview（快速路径），
        也可能是 bytearray（暂存路径），二者都支持下标 / len / 缓冲协议。
        """
        nonlocal n, skipped, c1, c2, c3, digest, total, comp
        L = len(buf)
        while off < L:
            # 与只读参照一致：剩余不足最小帧长（11 = v1 + 1 字节来源 + 2 长度
            # + 4 校验和 + 0 载荷）时不做任何头部判定，整段留作尾部残帧静默丢弃。
            # 因此落在短残帧里的坏版本/超长长度等都不会提前报错。
            if L - off < 11:
                break
            # 头部第一字节是版本，拿到即可判定 40001。
            v = buf[off]
            w = _WIDTH[v] if v < 4 else 0
            if w == 0:
                raise ValueError(40001)
            hsize = 7 + w
            # 头部尚未到齐（版本/来源编号/长度/校验和被跨片截断）：等更多字节。
            if L - off < hsize:
                break
            plen = buf[off + 1 + w] | (buf[off + 2 + w] << 8)
            if plen > _MAXPAY:
                raise ValueError(40002)
            need = hsize + plen
            if L - off < need:
                # 整帧未到齐（头部已齐、载荷或其一部分在后续片段）：等待。
                break

            payload_off = off + hsize
            frame_end = off + need
            if plen < 8:
                if L < frame_end:
                    # 短帧在尾部被截断：整帧未到齐，按残帧静默丢弃。
                    # 参照仅在整帧凑齐后才会计 40005，故这里必须先停。
                    break
                # 40005 跳过型：载荷长度不足 8 字节，不取值、不校验，丢弃继续。
                skipped += 1
            else:
                crc = (buf[off + 3 + w]
                      | (buf[off + 4 + w] << 8)
                      | (buf[off + 5 + w] << 16)
                      | (buf[off + 6 + w] << 24))
                # memoryview 切片不拷贝底层数据，crc32 直接吃缓冲。
                if zlib.crc32(buf[payload_off:frame_end]) != crc:
                    # 40004 跳过型：校验和不符，丢弃继续。
                    skipped += 1
                else:
                    val = _D.unpack_from(buf, payload_off)[0]
                    # 40003 致命型：NaN 或无穷（与参照同样的判定式）。
                    if val != val or val == _INF or val == -_INF:
                        raise ValueError(40003)
                    n += 1
                    digest ^= crc
                    if v == 1:
                        c1 += 1
                    elif v == 2:
                        c2 += 1
                    else:
                        c3 += 1
                    # Kahan 补偿求和，分支方向与只读参照完全一致。
                    t = total + val
                    if abs(total) >= abs(val):
                        comp += (total - t) + val
                    else:
                        comp += (val - t) + total
                    total = t
            off = frame_end
        return off

    for chunk in chunks:
        clen = len(chunk)
        consumed += clen
        if clen == 0:
            continue

        if not staging:
            # 快速路径：暂无残帧，直接在片段上零拷贝推进。
            mv = memoryview(chunk)
            off = process(mv, 0)
            if off < clen:
                # 尾部是不完整帧，拷入有界暂存，等待后续片段。
                staging += mv[off:]
                if len(staging) > stage_peak:
                    stage_peak = len(staging)
        else:
            # 暂存路径：把新片段并入暂存，处理后原地压实，仅留残帧。
            staging += chunk
            if len(staging) > stage_peak:
                stage_peak = len(staging)
            off = process(staging, 0)
            if off:
                del staging[:off]  # 原地删除已消费前缀，不新增大块缓冲。

    # 输入结束：暂存里不足一帧的尾部残帧静默丢弃（不报错）。

    s = total + comp
    # 与参照一致的最终有限性兜底。
    if s != s or s == _INF or s == -_INF:
        raise ValueError(40003)

    # ---- 模块级计数器：加锁更新，保证 8 线程并发下统计一致 ----
    with _LOCK:
        _STATS["bytes"] += consumed
        _STATS["frames"] += n
        if stage_peak > _STATS["staging"]:
            _STATS["staging"] = stage_peak

    return {"n": n, "skipped": skipped, "by_ver": [c1, c2, c3],
            "crc_xor": digest & _MASK32, "value_sum": s}
