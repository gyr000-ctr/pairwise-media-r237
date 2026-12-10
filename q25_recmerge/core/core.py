"""变长记录合并（现象：记录边界一变，合并出的合计与逐条重算对不上、取值还会错位到相邻记录）。

记录布局见 cases.py 的模块说明：版本字节、键、记录编号、取值个数与取值区；
版本 1 的取值区是 4 字节单精度，版本 2 是 8 字节双精度。
记录编号重复的按跳过型丢弃（同一编号只按首次计入）；最后不足一条记录的尾部字节静默丢弃。
返回 {"records", "n", "skipped", "total", "max_abs_record"}：计入记录条数、计入取值个数、
跳过记录条数、全部计入取值之和、单条记录取值合计绝对值的最大值（空输入五项全为 0）。
错误码：40001 版本字节不属于 1/2、40002 键不在 0..1023、40003 单条取值个数超过 1024、
40004 取值含 NaN 或无穷、40006 全部取值之和超出双精度范围（以上五类为致命型，终止当前调用）；
40005 记录编号重复（跳过型，丢弃该记录后继续）。同一记录命中多条时按
40001、40002、40003、40005、40004 的顺序取第一条。

实现要点
--------
* 单遍顺序扫描：逐记录头解析后直接把取值区交给 ``math.fsum``，不做按记录复制。
  每条记录的小计都是正确舍入值，``max_abs_record`` 直接取其最大值（精确值的舍入）。
* 快速合计：对小计再做一次 ``fsum``。两级舍入与整块一次舍入的偏差满足
  ``|Σ小计 - Σ取值| ≤ eps·Σ|小计|``。仅当 ``Σ|小计| ≤ 512·|合计|`` 时采用快路径
  （相对偏差 ≤ 1.1e-13）；跨记录强抵消时改走「计入记录取值视图 → 整块一次 fsum」，
  与整块正确舍入只差一次舍入（相对偏差 ≤ 1e-16）。
* 数值异常（记录小计上溢 / NaN / inf、合计上溢）统一退回定标整数精确累加；
  只有精确合计本身超出双精度范围时才报 40006。精确路径与只读参照同值。
* 跳过型去重：每线程一张 65536 项编号位图表（epoch 标记），O(1) 查改，
  不随调用新建集合；位图表按线程一次性预分配，合并过程不新增分配。
"""
import array
import math
import struct
import threading
from itertools import chain

_HDR = struct.Struct("<BHHH")
_KEYS = 1024
_MAXVALS = 1024
_NSEQ = 65536
_SCALE = 1 << 1074   # 次正规定标：任何有限双精度都是它的整数倍
_INF = float("inf")
_NINF = -_INF
_U32MAX = 0xFFFFFFFF
# 两级舍入的相对偏差上界 eps*Σ|小计|/|合计|；512 对应约 1.1e-13，留足 1e-12 余量。
_RATIO = 512

_STATS = {"calls": 0, "alloc": 0}
_LOCK = threading.Lock()
_tls = threading.local()


def reset_stats():
    _STATS["calls"] = 0
    _STATS["alloc"] = 0


def stats():
    """返回本模块计数器：调用次数、合并缓冲新增分配次数。"""
    return dict(_STATS)


class _Redo(Exception):
    """快路径的浮点中间量不可靠（上溢 / NaN / inf），改走精确路径。"""


def _alloc_seen():
    with _LOCK:
        _STATS["alloc"] += 1
    return array.array("I", bytes(_NSEQ * 4))


def _state():
    st = getattr(_tls, "st", None)
    if st is None:
        # 去重位图表按线程一次成型；合并过程只读写它，不产生新分配。
        st = _tls.st = [_alloc_seen(), 0]
    return st


# 导入线程先备好一份状态：首次调用（即便紧跟在 reset_stats 之后）不会产生新分配。
_state()


def _next_epoch(st):
    ep = st[1] + 1
    if ep > _U32MAX - 1:
        st[0][:] = bytes(_NSEQ * 4)
        ep = 1
    st[1] = ep
    return ep


def _scan(mv, L, seen, epoch, out):
    """产出每条计入记录的小计（正确舍入）；扫描结束后把四项小计写入 out。"""
    i = 0
    records = 0
    n = 0
    skipped = 0
    best = 0.0
    abs_sum = 0.0
    unpack = _HDR.unpack_from
    fsum = math.fsum
    isnan = math.isnan
    isinf = math.isinf
    while i + 7 <= L:
        ver, key, seq, nv = unpack(mv, i)
        if ver != 1 and ver != 2:
            raise ValueError(40001)
        if key >= _KEYS:
            raise ValueError(40002)
        if nv > _MAXVALS:
            raise ValueError(40003)
        end = i + 7 + nv * (4 if ver == 1 else 8)
        if end > L:
            break
        start = i + 7
        i = end
        if seen[seq] == epoch:
            skipped += 1
            continue
        seen[seq] = epoch
        records += 1
        n += nv
        if nv:
            part = fsum(mv[start:end].cast("f" if ver == 1 else "d"))
            if isnan(part) or isinf(part):
                # 逐记录小计上溢或非有限：精确路径按同样语义给出 40004/40006。
                raise _Redo
            if part < 0:
                mag = -part
            else:
                mag = part
            abs_sum += mag
            if mag > best:
                best = mag
            yield part
    out.append((records, n, skipped, best, abs_sum))


def _values(mv, L, seen, epoch):
    """仅产出计入记录的取值视图（供跨记录强抵消时整块一次 fsum 使用）。"""
    i = 0
    unpack = _HDR.unpack_from
    while i + 7 <= L:
        ver, key, seq, nv = unpack(mv, i)
        end = i + 7 + nv * (4 if ver == 1 else 8)
        if end > L:
            return
        start = i + 7
        i = end
        if nv and seen[seq] != epoch:
            seen[seq] = epoch
            yield mv[start:end].cast("f" if ver == 1 else "d")


def _exact(mv, st, epoch):
    """精确路径：按 2^-1074 定标整数累加，末了一次舍入（与只读参照同值）。"""
    L = len(mv)
    i = 0
    records = 0
    n = 0
    skipped = 0
    best = 0
    total = 0
    seen = st[0]
    unpack = _HDR.unpack_from
    while i + 7 <= L:
        ver, key, seq, nv = unpack(mv, i)
        if ver != 1 and ver != 2:
            raise ValueError(40001)
        if key >= _KEYS:
            raise ValueError(40002)
        if nv > _MAXVALS:
            raise ValueError(40003)
        end = i + 7 + nv * (4 if ver == 1 else 8)
        if end > L:
            break
        start = i + 7
        i = end
        if seen[seq] == epoch:
            skipped += 1
            continue
        seen[seq] = epoch
        records += 1
        n += nv
        part = 0
        if nv:
            for v in mv[start:end].cast("f" if ver == 1 else "d"):
                if v != v or v == _INF or v == _NINF:
                    raise ValueError(40004)
                num, den = v.as_integer_ratio()
                part += num * (_SCALE // den)
        total += part
        if part < 0:
            part = -part
        if part > best:
            best = part
    try:
        ftotal = total / _SCALE
    except OverflowError:
        raise ValueError(40006)
    try:
        fbest = best / _SCALE
    except OverflowError:
        raise ValueError(40006)
    return {"records": records, "n": n, "skipped": skipped,
            "total": ftotal, "max_abs_record": fbest}


def merge(blob):
    """blob: 首尾相接的记录块（bytes/bytearray/memoryview）。

    返回 {"records", "n", "skipped", "total", "max_abs_record"}；错误码见模块说明。
    """
    with _LOCK:
        _STATS["calls"] += 1
    mv = memoryview(blob)
    if mv.format != "B" or mv.itemsize != 1:
        mv = mv.cast("B")
    L = len(mv)
    st = _state()
    seen = st[0]
    epoch = _next_epoch(st)
    out = []
    gen = _scan(mv, L, seen, epoch, out)
    try:
        total = math.fsum(gen)
    except (OverflowError, _Redo):
        # 外层小数上溢但精确合计可能仍在范围内：改走定标整数精确路径。
        return _exact(mv, st, _next_epoch(st))
    records, n, skipped, best, abs_sum = out[0]
    if total != total or total == _INF or total == _NINF:
        return _exact(mv, st, _next_epoch(st))
    if abs_sum > _RATIO * (total if total >= 0 else -total):
        # 跨记录强抵消：两级舍入的误差界不再够小，改用整块一次正确舍入。
        try:
            total = math.fsum(chain.from_iterable(_values(mv, L, seen, _next_epoch(st))))
        except OverflowError:
            return _exact(mv, st, _next_epoch(st))
        if total != total or total == _INF or total == _NINF:
            return _exact(mv, st, _next_epoch(st))
    return {"records": records, "n": n, "skipped": skipped,
            "total": total, "max_abs_record": best}
