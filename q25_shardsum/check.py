
"""公开检查：功能 / 精度 / 资源 / 边界 / 性能 / 稳定性，与两条只读参照同时比对。"""
import gc
import sys
import threading
import time
import tracemalloc

import cases
import core
import witness

REL = 1e-12
MEM_MAX = 4096
ACCEL = 20.0
DROP = 0.10


def fail(msg):
    print("FAIL %s" % msg)
    sys.exit(1)


def best_pair(a, b, reps=3):
    """参照实现与当前实现交错计时，各取最小值，抵消机器抖动。"""
    gc.disable()
    try:
        ta = float("inf")
        tb = float("inf")
        for _ in range(reps):
            t0 = time.perf_counter()
            a()
            dt = time.perf_counter() - t0
            if dt < ta:
                ta = dt
            t0 = time.perf_counter()
            b()
            dt = time.perf_counter() - t0
            if dt < tb:
                tb = dt
        return ta, tb
    finally:
        gc.enable()


def per_unit_pair(small, big, n_small, n_big, reps=9):
    """大小两档交错计时并各取最小值，返回每个元素的耗时（秒）。"""
    gc.disable()
    try:
        ta = float("inf")
        tb = float("inf")
        for _ in range(reps):
            t0 = time.perf_counter()
            small()
            dt = time.perf_counter() - t0
            if dt < ta:
                ta = dt
            t0 = time.perf_counter()
            big()
            dt = time.perf_counter() - t0
            if dt < tb:
                tb = dt
        return ta / n_small, tb / n_big
    finally:
        gc.enable()


def peak_of(fn):
    tracemalloc.start()
    tracemalloc.reset_peak()
    r = fn()
    _cur, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return r, peak

import array
import math
import random
from fractions import Fraction

IDS = 4096
SCALE = 1 << 1074


def exact(shards):
    """第二条参照：按 2^-1074 定标整数累加（与只读参照算法不同），末了一次舍入。"""
    seen = set()
    total = 0
    peak = 0
    n = 0
    skipped = 0
    for sid, scale, blob in shards:
        size = len(blob)
        if sid in seen:
            skipped += 1
            continue
        seen.add(sid)
        n += size // 8
        mv = memoryview(blob)
        if mv.format != "d" or mv.itemsize != 8:
            mv = mv.cast("d")
        fs = Fraction(scale)
        for v in mv:
            frac = Fraction(v) * fs
            iv = frac.numerator * (SCALE // frac.denominator)
            total += iv
            if iv < 0:
                iv = -iv
            if iv > peak:
                peak = iv
    try:
        ftotal = total / SCALE
    except OverflowError:
        raise ValueError(40006)
    try:
        best = peak / SCALE
    except OverflowError:
        raise ValueError(40006)
    return {"n": n, "skipped": skipped, "total": ftotal,
            "mean": (ftotal / n) if n else 0.0, "max_abs_value": best}


def verify(got, exp, tag):
    if not isinstance(got, dict):
        fail("%s 返回值不是字典" % tag)
    for k in ("n", "skipped"):
        if got.get(k) != exp[k]:
            fail("%s %s=%r 期望 %r" % (tag, k, got.get(k), exp[k]))
    for k in ("total", "mean", "max_abs_value"):
        try:
            g = float(got.get(k))
        except (TypeError, ValueError):
            fail("%s %s 不是数值" % (tag, k))
        if abs(g - exp[k]) > REL * max(abs(exp[k]), 1e-300):
            fail("%s %s=%r 期望 %r" % (tag, k, g, exp[k]))


def both(sh, tag):
    verify(core.merge(sh), exact(sh), tag + "/定标重算")
    verify(core.merge(sh), witness.merge(sh), tag + "/只读参照")


def regroup(sh, mode, seed=7):
    """把同一批取值重新分片：只改分片边界，取值序列不变。"""
    rnd = random.Random(seed)
    vals = []
    for _sid, scale, blob in sh:
        if scale != 1.0:
            raise ValueError("重切语料必须尺度为 1")
        vals.extend(memoryview(blob).cast("d"))
    if mode == "one":
        groups = [vals]
    elif mode == "pairs":
        groups = [vals[i:i + 2] for i in range(0, len(vals), 2)]
    elif mode == "pervalue":
        groups = [[v] for v in vals]
    elif mode == "random":
        cuts = sorted(rnd.sample(range(len(vals) + 1), min(9, len(vals))))
        groups = []
        prev = 0
        for c in cuts:
            groups.append(vals[prev:c])
            prev = c
        groups.append(vals[prev:])
    elif mode == "skipempty":
        groups = []
        for v in vals:
            if len(groups) % 2 == 0:
                groups.append([])
            groups.append([v])
    else:
        raise ValueError(mode)
    out = []
    for i, g in enumerate(groups):
        out.append((i, 1.0, array.array("d", g).tobytes()))
    return out


def main():
    # 一、功能：等规模 / 悬殊尺度 / 单分片 / 大量小分片 / 参差 / 含重放
    for case in ("uniform", "scaled", "single", "many", "ragged", "replay", "bleed"):
        sh, _n = cases.shards(case, 7)
        both(sh, case)
    verify(core.merge([]),
           {"n": 0, "skipped": 0, "total": 0.0, "mean": 0.0, "max_abs_value": 0.0}, "空输入")

    # 二、不变量：同一批取值按五种分片粒度重切，五项逐项一致
    base = cases.shards("uniform", 13)[0]
    exp = exact(base)
    ref = witness.merge(base)
    rnd = random.Random(13)
    one = [cases.shard(0, [rnd.gauss(0.0, 1.0) for _ in range(600)])]
    exp1 = exact(one)
    ref1 = witness.merge(one)
    for mode in ("one", "pairs", "pervalue", "random", "skipempty"):
        parts = regroup(one, mode)
        verify(core.merge(parts), exp1, "重切/%s" % mode)
        verify(core.merge(parts), ref1, "重切/%s" % mode)
    # 跨分片抵消：同一批取值按五种粒度重切后合计都必须精确等于 64
    bleed_vals = [1e16, 1.0, -1e16] * 64
    one_b = [cases.shard(0, bleed_vals)]
    exp_b = exact(one_b)
    for mode in ("one", "pairs", "pervalue", "random", "skipempty"):
        parts = regroup(one_b, mode)
        verify(core.merge(parts), exp_b, "跨分片抵消/%s" % mode)
    # 分片顺序任意打乱后仍然一致
    shuffled = list(base)
    random.Random(5).shuffle(shuffled)
    verify(core.merge(shuffled), exp, "打乱顺序")
    verify(core.merge(shuffled), ref, "打乱顺序")
    # 整段重放两轮：重复编号被跳过，其余四项不变
    replay = list(base) + list(base)
    got = core.merge(replay)
    exp2 = dict(exp)
    exp2["skipped"] = len(base)
    verify(got, exp2, "整段重放")
    if got["skipped"] != len(base):
        fail("整段重放跳过数 %r 期望 %d" % (got.get("skipped"), len(base)))

    # 三、精度：1e±150 悬殊尺度、1e16 近抵消、次正规、跨上限中间量
    for case in ("huge", "cancel", "subnormal", "over"):
        sh, _n = cases.shards(case, 9)
        both(sh, case)

    # 四、边界与畸形：逐类唯一错误编号；跳过型继续，致命型终止
    good = cases.shards("uniform", 5)[0]
    bad = [
        (40001, [(-1, 1.0, array.array("d", [1.0]).tobytes())]),
        (40001, [(IDS, 1.0, array.array("d", [1.0]).tobytes())]),
        (40002, [(0, 1.0, b"")] * 8193),
        (40003, [(0, 1.0, array.array("d", [1.0]).tobytes() + b"\x00" * 7)]),
        (40004, [(0, 0.0, array.array("d", [1.0]).tobytes())]),
        (40004, [(0, -1.0, array.array("d", [1.0]).tobytes())]),
        (40004, [(0, float("nan"), array.array("d", [1.0]).tobytes())]),
        (40004, [(0, float("inf"), array.array("d", [1.0]).tobytes())]),
        (40005, [(0, 1.0, array.array("d", [1.0, float("nan")]).tobytes())]),
        (40005, [(0, 1.0, array.array("d", [float("inf")]).tobytes())]),
        (40005, [(0, 1.0, array.array("d", [float("-inf")]).tobytes())]),
        (40006, [(0, 1.0, array.array("d", [1e308, 1e308]).tobytes())]),
        (40006, [(0, 2.0, array.array("d", [1e308, 1e308]).tobytes())]),
    ]
    for code, sh in bad:
        try:
            core.merge(sh)
            fail("畸形分片 %d 未报错" % code)
        except ValueError as e:
            if not e.args or e.args[0] != code:
                fail("畸形分片错误码 %r 期望 %d" % (e.args[:1], code))
        except Exception as e:  # noqa: BLE001
            fail("畸形分片抛了 %r 期望 ValueError(%d)" % (type(e).__name__, code))
    # 跳过型：零字节分片与重复编号都不算错
    skipcase = [(0, 1.0, array.array("d", [2.0, 4.0]).tobytes()),
                (1, 1.0, b""),
                (0, 1.0, array.array("d", [9.0]).tobytes()),
                (2, 1.0, b"")]
    got = core.merge(skipcase)
    if got["n"] != 2 or got["skipped"] != 1 or got["total"] != 6.0:
        fail("跳过型处理不对：%r" % (got,))
    both(good, "坏输入之后复算")

    # 五、资源：4 KB / 1 MB / 4 MB 三档，新增内存峰值与工作缓冲分配
    for name, nshards in (("4KB", 1), ("1MB", 256), ("4MB", 1024)):
        sh = list(cases.gen_shards(nshards))
        core.reset_stats()
        _r, peak = peak_of(lambda: core.merge(sh))
        st = core.stats()
        if peak > MEM_MAX:
            fail("%s 单次调用新增内存峰值 %d 字节超过 %d" % (name, peak, MEM_MAX))
        if st.get("alloc", 0) != 0:
            fail("%s 工作缓冲被新增分配了 %d 次" % (name, st["alloc"]))

    # 六、性能：与只读参照比吞吐，且规模放大 10 倍后每取值耗时涨幅不超过 10%
    bulk, _n = cases.shards("bulk", 12)
    tb, tn = best_pair(lambda: witness.merge(bulk), lambda: core.merge(bulk))
    got = core.merge(bulk)
    verify(got, witness.merge(bulk), "性能档")
    ratio = tb / max(tn, 1e-9)
    if ratio < ACCEL:
        fail("吞吐只有只读参照的 %.2f 倍（参照 %.1f ms，当前 %.3f ms）"
             % (ratio, tb * 1e3, tn * 1e3))
    small, _n = cases.shards("bulk", 21, 32)
    big, _n = cases.shards("big", 22, 320)
    core.merge(small)
    core.merge(big)
    t_small, t_big = per_unit_pair(lambda: core.merge(small),
                                   lambda: core.merge(big), 32 * 512, 320 * 512)
    if t_big > (1.0 + DROP) * t_small:
        fail("规模放大 10 倍后每取值耗时从 %.1f ns 涨到 %.1f ns（超过 %.0f%%）"
             % (t_small * 1e9, t_big * 1e9, DROP * 100))

    # 七、稳定性：8 线程并发结果与单线程一致
    docs = []
    for case in ("uniform", "scaled", "many", "cancel"):
        sh, _n = cases.shards(case, 31)
        docs.append((sh, exact(sh)))
    errors = []
    barrier = threading.Barrier(8)

    def work(k):
        try:
            barrier.wait()
            for r in range(2):
                sh, exp = docs[(k + r) % len(docs)]
                verify(core.merge(sh), exp, "并发%d" % k)
        except SystemExit:
            errors.append("线程 %d 断言失败" % k)
        except Exception as e:  # noqa: BLE001
            errors.append("线程 %d 抛 %r" % (k, e))

    threads = [threading.Thread(target=work, args=(k,)) for k in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    if errors:
        fail("并发不一致: " + errors[0])
    for sh, exp in docs:
        verify(core.merge(sh), exp, "并发后复算")

    # 八、工具链
    import bench
    bench.main()
    print("OK shardsum")
    sys.exit(0)


if __name__ == "__main__":
    main()
