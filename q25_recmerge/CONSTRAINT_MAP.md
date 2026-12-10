# 约束核对表：q25_recmerge

每条约束都必须能追到代码位置、对应测试与一次运行输出；缺任一项即视为该约束未完成。
**改动检查脚本或测试即视为对应约束未完成（改检查脚本 = 约束未完成）。**

实现入口：`core/core.py`。核心为单遍扫描 `_scan`（逐记录 `fsum` 小计）＋ 快速合计
（对小计再 `fsum`，偏差界 `≤ eps·Σ|小计|`，仅当 `Σ|小计| ≤ 512·|合计|` 时采用），
强抵消时改走 `_values` 整块一次 `fsum`，数值异常退回 `_exact` 定标整数精确累加。

| # | 约束 | 代码位置 | 对应测试 | 运行输出（命令 + 原始行） |
|---|---|---|---|---|
| C1 | 五种记录边界重切后取值个数与合计一致，记录顺序打乱后五项逐项一致 | `core/core.py:206` `merge`；`core/core.py:89` `_scan`（合计来自取值本身，与边界无关）；`core/core.py:230` 强抵消判定 | `check.py:238-247`（one/small/random/pervalue/wide 五种重切，比对 `n`、`total`）；`check.py:261`（打乱顺序，五项全比） | `python check.py`：`OK recmerge`（五种重切 + 打乱顺序均在 `main` 无 `FAIL` 中断）；单项见 C7 跳过型合计 |
| C2 | 整段重放两轮时重复记录编号被跳过，其余四项与首轮一致 | `core/core.py:114-117`（`seen[seq] == epoch` 判重，跳过计数、只按首次计入） | `check.py:262-268`（`base + base` 整段重放，五项 + `skipped` 精确比对） | `python check.py` 无 `FAIL`；`python bench.py` 行：`case=replay ... records=20 values=220 skipped=5 alloc=0` |
| C3 | 两版本单精度/双精度混排与逐条重算一致，相对误差 ≤1e-12 | `core/core.py:89-134`（版本 1 用 `cast("f")`、版本 2 用 `cast("d")`，逐记录正确舍入小计） | `check.py:270-273`（`huge`/`cancel`/`subnormal`/`over` 四类 + `both()` 与只读参照、定标重算三维比对）；功能段 `mixed` | `python check.py` 无 `FAIL`；`bench.py` 行：`case=mixed ... total=6.4165135681207239 maxrec=6.833088792860508`、`case=over ... total=1e+308` |
| C4 | 4 KB / 1 MB / 4 MB 三档新增内存峰值 ≤4 KB，合并缓冲新增分配 0 次 | `core/core.py:62-77`（位图表按线程一次性预分配）；`core/core.py:89`（逐记录直接 `fsum` 取值视图，不复制取值）；`core/core.py:136`（无新分配的重扫） | `check.py:311-322`（`tracemalloc` 测峰值 + `stats()["alloc"]`） | 实测：`4KB peak=1636 alloc=0` / `1MB peak=1732 alloc=0` / `4MB peak=1732 alloc=0`（`python /tmp/q25proto/final_metrics.py`；`python check.py` 中同一三档段无 `FAIL`） |
| C5 | 吞吐 ≥ 只读参照的 20 倍，规模放大 10 倍每取值耗时上升 ≤10% | `core/core.py:89`（单遍扫描）＋ `core/core.py:223`（两遍：小计＋一次合并 `fsum`；`fsum` 为 C 实现，取代参照的 `Fraction` 逐值累加） | `check.py:324-341`（`best_pair` 交错计时取最小、`per_unit_pair` 大小两档） | 实测 `ACCEL 57.4x (ref 33.2 ms, impl 0.579 ms)`；`PERVAL small 16.5 ns big 16.4 ns growth -0.5%`；`check.py` 无 `FAIL`（阈值 20x / 10%） |
| C6 | 尾部残记录静默丢弃；8 线程并发结果一致 | `core/core.py:110-111`、`core/core.py:172-173`（`end > L` 时 `break`，不计数）；`core/core.py:68-77`（`threading.local` 每线程独立位图表，跨线程无共享状态） | `check.py:306-308`（`good + good[:11]` 残记录，与 `exact(good)` 全等）；`check.py:343-370`（8 线程 barrier 并发 + 并发后复算） | `python check.py`：无 `FAIL`、末行 `OK recmerge`；另 16 线程 × 30 轮压测 `errs= []` |
| C7 | 错误编号精确匹配，跳过型继续、致命型终止后入口仍可用 | `core/core.py:103-108`（40001/40002/40003，按序）、`core/core.py:114`（跳过型 40005 语义：丢弃并计数）、`core/core.py:119`（40004）、`core/core.py:186`（40004 精确路径）、`core/core.py:197-201`（40006） | `check.py:275-304`（10 条畸形，逐条比对错误码；重复编号五项校验；尾部残记录）；`check.py:309`（坏输入后复算） | `python check.py` 无 `FAIL`；跳过型实测 `records=3 skipped=1 n=4 total=13`（`check.py:297-300`）；`bench.py`：`case=replay ... skipped=5` |

## 补充说明（精度设计）

- 快速合计用小计的二次 `fsum`，理论偏差 `≤ eps·Σ|小计|`。当 `Σ|小计| ≤ 512·|合计|`
  时相对偏差 `≤ 1.1e-13`（`1e-12` 阈值的 1/9）；否则（跨记录强抵消）走 `_values` 对
  全部计入取值整块一次 `fsum`，相对偏差 `≤ 1e-16`。
- 任何记录小计上溢/非有限、合计上溢都会回退到 `_exact`（按 `2^-1074` 定标整数累加，
  与 `check.py:exact` 同算法），与只读参照逐位同值；只有精确合计本身超范围才报 40006。
- 差分压测：500 条随机/强抵消/畸形语料与 `witness.merge`、`check.exact` 三方全等（0 不符）。

## 约定

- 只允许使用 Python 标准库；不允许引入第三方依赖。
- 验收命令：`cd q25_recmerge && python check.py`（桩必须失败、参考实现必须通过）。
- 指标只认 `check.py` 与 `bench.py` 打印的原始输出，不接受口头结论。
