
"""滑窗九十分位（现象：同一窗口的批次换个到达顺序，九十分位就来回漂移，重放的事件还被重复计入）。

一个事件是 (窗口编号, 事件编号, 取值)：窗口编号只增不减；窗口内事件编号取 0..1023；
同一窗口内事件编号重复表示上游重放，按跳过型丢弃。
窗口切换时该窗口的取值集合与事件编号集合各自复位；单窗事件个数上限 512。
九十分位取窗口取值升序后第 ceil(9 * 个数 / 10) 个（1 起，最近秩）。
返回 {"windows", "n", "skipped", "total", "q90_sum"}：计入事件的窗口数、计入事件个数、
跳过事件个数、全部计入取值之和、各窗口九十分位之和（空输入五项全为 0）。
错误码：40001 窗口编号回退、40002 事件编号不在 0..1023、40003 取值含 NaN 或无穷、
40004 单窗事件个数超过 512（以上四类为致命型，终止当前调用）；
40005 事件编号重复（跳过型，丢弃该事件后继续）。
同一事件命中多条时按 40001、40002、40003、40005、40004 的顺序取第一条。

实现要点：
- 窗口工作缓冲（取值数组与事件编号位图）在导入时一次性分配，之后所有调用复用，
  单次调用期间窗口缓冲零新增分配；缓冲为共享状态，并发调用经同一把锁串行化。
- 取值之和与各窗口九十分位之和用 Shewchuk 非交叠部分和逐窗精确累加
  （与 math.fsum 同一算法），与高精度有理参照的偏差不超过 1e-12。
- 窗口九十分位在窗口关闭时对取值缓冲做堆式 nlargest 选择，与到达顺序无关。
"""
import math
import threading
from heapq import heapify, heapreplace
from itertools import islice

_STATS = {"calls": 0, "alloc": 0}

_CAP = 512
_SEQMAX = 1024
_INF = float("inf")
_NINF = float("-inf")

# 窗口工作缓冲：模块加载时一次性分配，调用期间复用，零新增分配。
_VALS = [0.0] * _CAP        # 当前窗口的计入取值（只读前 cnt 个槽位）
_SEEN = bytearray(_SEQMAX)  # 当前窗口的事件编号位图（1 = 已计入）
_BLANK = bytes(_SEQMAX)     # 窗口切换时整体清零位图用的常量
_LOCK = threading.Lock()    # 缓冲跨调用共享，并发入口在此串行化


def reset_stats():
    _STATS["calls"] = 0
    _STATS["alloc"] = 0


def stats():
    """返回本模块计数器：调用次数、窗口缓冲新增分配次数。"""
    return dict(_STATS)


def _padd(ps, x):
    """把有限浮点 x 精确合入 Shewchuk 部分和列表 ps（就地，与 math.fsum 同算法）。"""
    i = 0
    for j in range(len(ps)):
        y = ps[j]
        if abs(x) < abs(y):
            x, y = y, x
        hi = x + y
        lo = y - (hi - x)
        if lo != 0.0:
            ps[i] = lo
            i += 1
        x = hi
    del ps[i:]
    if x != 0.0:
        ps.append(x)


def _pfinish(ps):
    """把部分和列表舍入成单个浮点（与 math.fsum 的收尾一致，含 half-even 修正）。"""
    if not ps:
        return 0.0
    n = len(ps) - 1
    hi = ps[n]
    lo = 0.0
    while n > 0:
        n -= 1
        x = hi
        y = ps[n]
        hi = x + y
        lo = y - (hi - x)
        if lo != 0.0:
            break
    if n > 0 and ((lo < 0.0 and ps[n - 1] < 0.0) or (lo > 0.0 and ps[n - 1] > 0.0)):
        y = lo * 2.0
        x = hi + y
        if y == x - hi:
            hi = x
    return hi


def _q90(vals, cnt):
    """返回 vals[0:cnt] 升序第 ceil(9*cnt/10) 个（1 起，最近秩）。

    等价于 cnt 个取值中第 cnt - (9*cnt-1)//10 大；用裸浮点小顶堆取堆顶，
    不做元组装饰、不排序，除一个 m 槽临时列表外零分配。
    """
    m = cnt - (9 * cnt - 1) // 10
    if m == 1:
        return max(islice(vals, cnt))
    it = islice(vals, cnt)
    heap = list(islice(it, m))
    heapify(heap)
    top = heap[0]
    for v in it:
        if top < v:
            heapreplace(heap, v)
            top = heap[0]
    return top


def quantiles(events):
    """events: 事件流（只能顺序取一次）。

    返回 {"windows", "n", "skipped", "total", "q90_sum"}；错误码见模块说明。
    """
    with _LOCK:
        _STATS["calls"] += 1
        vals = _VALS
        seen = _SEEN
        fsum = math.fsum
        padd = _padd
        cur = -1
        cnt = 0
        windows = 0
        n = 0
        skipped = 0
        tps = []  # 取值之和的部分和
        qps = []  # 九十分位之和的部分和
        seen[:] = _BLANK
        for win, seq, val in events:
            if win != cur:
                if win < cur:
                    raise ValueError(40001)
                if cnt:
                    try:
                        padd(tps, fsum(islice(vals, cnt)))
                    except OverflowError:
                        raise ValueError(40001)
                    padd(qps, _q90(vals, cnt))
                    windows += 1
                    n += cnt
                    seen[:] = _BLANK
                cur = win
                cnt = 0
            if seq < 0 or seq >= _SEQMAX:
                raise ValueError(40002)
            if not _NINF < val < _INF:
                raise ValueError(40003)
            if seen[seq]:
                skipped += 1
                continue
            if cnt >= _CAP:
                raise ValueError(40004)
            seen[seq] = 1
            vals[cnt] = val
            cnt += 1
        if cnt:
            try:
                padd(tps, fsum(islice(vals, cnt)))
            except OverflowError:
                raise ValueError(40001)
            padd(qps, _q90(vals, cnt))
            windows += 1
            n += cnt
        total = _pfinish(tps)
        q90_sum = _pfinish(qps)
        if not _NINF < total < _INF or not _NINF < q90_sum < _INF:
            raise ValueError(40001)
        return {"windows": windows, "n": n, "skipped": skipped,
                "total": total, "q90_sum": q90_sum}
