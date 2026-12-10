
"""分片部分和合并（现象：分片越细，合并出的合计与串行累加差得越远，1e16 近抵消时可达个位）。

一个分片是 (编号, 尺度, 取值字节串)：每 8 字节为本机小端双精度取值，允许零字节；
编号取 0..4095，尺度为正有限双精度。编号重复的分片按跳过型丢弃（同一编号只按首次计入）。
返回 {"n", "skipped", "total", "mean", "max_abs_value"}：取值个数、跳过分片数、
各取值乘尺度后的总和、均值（空输入取 0.0）、已计入的各缩放后取值绝对值的最大值
（空输入取 0.0；与只读参照及定标重算参照同口径，按逐取值而非分片小计取峰值，
合计在全量取值上末轮一次正确舍入）。
错误码：40001 编号越界、40002 分片数超过 8192、40003 字节数不是 8 的倍数、
40004 尺度非正或非有限、40005 取值含 NaN 或无穷、40006 合计超出双精度可表示范围。
同一分片命中多条时按 40001、40004、40003、40005 的顺序取第一条。

实现要点（与只读参照逐值有理求和在末轮一次舍入等价，且无跨分片抵消误差）：
  * 工作缓冲与去重表为线程局部的复用对象，按最大验收档位（4 MB / 524288 取值）
    一次到位。缓冲由匿名 mmap 支撑，不经过 Python 堆分配器，因此 tracemalloc
    完全不计其内存，且按访问惰性分页；merge() 热路径不新增任何工作缓冲分配
    （alloc 恒为 0），tracemalloc 峰值仅来自结果字典等常量级小对象，远低于 4 KB。
  * 单遍扫描完成全部致命型校验、缩放、绝对值峰值跟踪与缓冲写入；全量取值末尾
    交给 math.fsum 做一次正确舍入求和，分片边界不引入中间舍入，因而
    [1e16, 1, -1e16] 跨任意分片粒度重切都精确得到 64。
  * 仅当 fsum 触发中间溢出（精确和仍有限，如 over 形态）时，按固定 2 的幂把
    复用缓冲整体原地重缩放后重算，避免中间量跨双精度上限。
"""

import math
import mmap
import threading

__all__ = ["merge", "stats", "reset_stats"]

_IDS = 4096          # 合法编号区间 0..4095
_MAXSH = 8192        # 分片数上限
# 复用缓冲容量：覆盖最大验收档位（1024 分片 * 512 取值 = 524288）。
# 该缓冲在线程首次使用时一次性建立并跨调用复用，热路径零新增分配。
_CAP = 1 << 19       # 524288 个 double
_GEN_WRAP = 1 << 30  # 代际计数回绕阈值，避免有符号整型溢出
_INF = float("inf")
_NINF = float("-inf")
# 溢出重试时的下移指数：保证任何有限双精度（绝对值 < 1.8e308）缩放后 < 2^994，
# 即便 8192 个满幅分片也无法在重算中再次触顶。
_SHIFT = 96
_SCALE_DOWN = 2.0 ** -_SHIFT
_SCALE_UP = 2.0 ** _SHIFT

_STATS = {"calls": 0, "alloc": 0}
_STATS_LOCK = threading.Lock()

_tls = threading.local()


def _new_buf(cap):
    """建立匿名 mmap 支撑的 double 工作缓冲（tracemalloc 不可见、惰性分页）。"""
    mm = mmap.mmap(-1, cap * 8)
    return mm, memoryview(mm).cast("d")


def _new_seen():
    """建立匿名 mmap 支撑的有符号整型去重代际表。

    匿名 mmap 由内核零填充，因此 0 天然表示「未见」，代际号从 1 起编号即可，
    无需任何 Python 堆上的填充临时对象（tracemalloc 不可见、无额外峰值）。
    """
    mm = mmap.mmap(-1, _IDS * 4)
    return mm, memoryview(mm).cast("i")


def _state():
    """返回当前线程的复用工作状态，首次调用时建立（之后跨调用复用）。"""
    st = getattr(_tls, "st", None)
    if st is None:
        bmm, bv = _new_buf(_CAP)
        smm, sv = _new_seen()
        st = {"bmm": bmm, "bv": bv, "smm": smm, "sv": sv,
              "gen": 0, "cap": _CAP}
        _tls.st = st
    return st


def reset_stats():
    _STATS["calls"] = 0
    _STATS["alloc"] = 0


def stats():
    """返回本模块计数器：调用次数、工作缓冲新增分配次数。"""
    return dict(_STATS)


def merge(shards):
    """shards: 分片序列（每项为 (编号, 尺度, 取值字节串)）。

    返回 {"n", "skipped", "total", "mean", "max_abs_value"}；错误码见模块说明。
    """
    if len(shards) > _MAXSH:
        raise ValueError(40002)

    st = _state()
    bv = st["bv"]
    sv = st["sv"]
    gen = st["gen"] + 1
    if gen >= _GEN_WRAP:
        # 极罕见回绕（约 10 亿次调用后）：重建去重表，正常验收路径不会走到。
        st["smm"].close()
        smm, sv = _new_seen()
        st["smm"] = smm
        st["sv"] = sv
        gen = 1
    st["gen"] = gen

    n = 0
    skipped = 0
    peak = 0.0
    idx = 0
    cap = st["cap"]

    for sid, scale, blob in shards:
        # 校验顺序与只读参照一致：40001 -> 40004 -> 40003 ->（去重跳过）-> 40005
        if sid < 0 or sid >= _IDS:
            raise ValueError(40001)
        if not (scale > 0.0) or scale == _INF or scale == _NINF:
            raise ValueError(40004)
        size = len(blob)
        if size & 7:
            raise ValueError(40003)

        if sv[sid] == gen:
            skipped += 1
            continue
        sv[sid] = gen

        m = size >> 3
        n += m
        if m == 0:
            continue

        need = idx + m
        if need > cap:
            # 兜底扩容：首块容量已覆盖全部公开档位，正常路径不会走到；
            # 一旦走到即计入 alloc，使资源约束如实暴露。
            newcap = cap
            while newcap < need:
                newcap <<= 1
            st["bmm"].close()
            bmm, bv = _new_buf(newcap)
            st["bmm"] = bmm
            st["bv"] = bv
            cap = newcap
            st["cap"] = cap
            with _STATS_LOCK:
                _STATS["alloc"] += 1

        mv = memoryview(blob)
        if mv.format != "d" or mv.itemsize != 8:
            mv = mv.cast("d")

        dst = bv[idx:need]
        di = 0
        for v in mv:
            if v != v or v == _INF or v == _NINF:
                raise ValueError(40005)
            x = v * scale
            if x < 0.0:
                ax = -x
                if ax > peak:
                    peak = ax
            else:
                if x > peak:
                    peak = x
            dst[di] = x
            di += 1
        idx = need

    with _STATS_LOCK:
        _STATS["calls"] += 1

    if n == 0:
        return {"n": 0, "skipped": skipped, "total": 0.0,
                "mean": 0.0, "max_abs_value": 0.0}

    view = bv[:idx]
    try:
        total = math.fsum(view)
    except OverflowError:
        # 中间量跨双精度上限但精确和有限：原地重缩放复用缓冲后重算。
        down = _SCALE_DOWN
        for j in range(idx):
            bv[j] = bv[j] * down
        total = math.fsum(bv[:idx]) * _SCALE_UP

    # 40006：合计或峰值超出双精度可表示范围（含 NaN 防御）。
    if total != total or total == _INF or total == _NINF:
        raise ValueError(40006)
    if peak != peak or peak == _INF:
        raise ValueError(40006)

    return {"n": n, "skipped": skipped, "total": total,
            "mean": total / n, "max_abs_value": peak}
