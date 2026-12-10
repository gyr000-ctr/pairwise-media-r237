# 约束核对表：q25_winquant

每条约束都必须能追到代码位置、对应测试与一次运行输出；缺任一项即视为该约束未完成。
**改动检查脚本或测试即视为对应约束未完成（改检查脚本 = 约束未完成）。**

| # | 约束 | 代码位置 | 对应测试 | 运行输出（命令 + 原始行） |
|---|---|---|---|---|
| C1 | 同一窗口的批次任意排列、整体重放两轮后五项逐项一致 | `core/core.py:112-176`（`quantiles` 主循环：计入只依赖窗口内事件编号集合，与到达顺序无关）；`core/core.py:92`（`_q90` 堆式选择，只依赖取值多重集合） | `check.py` 第二节「窗口内重排1/2/3」「重放多轮」 | `cd q25_winquant && python check.py` → `OK winquant` |
| C2 | 重复事件编号按跳过型丢弃并计数，其余四项不变 | `core/core.py:150-153`（`if seen[seq]: skipped += 1; continue`）；位图 `_SEEN` 见 `core/core.py:36` | `check.py` 第四节「跳过型」断言 `n=4, skipped=1, windows=2, total=13.0` | `python check.py` → `OK winquant`；`python bench.py` → `case=replay events=624 windows=6 skipped=240 alloc=0` |
| C3 | 满窗 / 稀疏窗 / 单事件窗 / 尺寸混排 / 含重放 / 空输入六类形态与两条参照一致 | `core/core.py:112-176`；空输入走 `_pfinish([])` 返回 `0.0`（`core/core.py:69-71`） | `check.py` 第一节五形态 `both()` 双参照比对 + 空输入断言 | `python bench.py` → `case=full ... q90=10.285746414524715` / `case=sparse ...` / `case=single ...` / `case=mixed ...` / `case=replay ...`；`python check.py` → `OK winquant` |
| C4 | 4 KB / 1 MB / 4 MB 三档新增内存峰值 ≤4 KB，窗口缓冲新增分配 0 次 | 缓冲导入时一次性分配、调用期复用：`core/core.py:35-37`（`_VALS`/`_SEEN`/`_BLANK`）；`_q90` 不造装饰元组（`core/core.py:92-109`） | `check.py` 第五节三档 `peak_of` + `stats()["alloc"]` | 实测：`C4 4KB peak=1201 alloc=0`、`C4 1MB peak=1529 alloc=0`、`C4 4MB peak=1505 alloc=0`（`check.py` 内同一 `peak_of` 逻辑）；`python check.py` → `OK winquant` |
| C5 | 吞吐 ≥ 只读参照的 20 倍，规模放大 10 倍每事件耗时上升 ≤10% | 热循环 `core/core.py:129-158`（每事件 O(1)）；窗口关闭 O(cnt·log m)：`core/core.py:131-138, 160-165` | `check.py` 第六节 `best_pair` 与 `per_unit_pair` | 实测：`C5 ratio=47.42 witness=85.9ms ours=1.811ms`、`C5 per-event small=99.6ns big=101.0ns rise=1.35%`；`python bench.py` → `bulk events=16384 events_per_s=10516863` |
| C6 | 病态数值九十分位与高精度参照差 ≤1e-12；8 线程并发一致 | Shewchuk 精确部分和 `_padd`/`_pfinish`（`core/core.py:51-89`，与 `math.fsum` 同算法）；并发经 `_LOCK` 串行化（`core/core.py:38, 117`） | `check.py` 第三节「numeric/次正规/近零抵消」、第七节 8 线程 | 实测：`C6 worst rel diff vs witness = 1.93e-16`；`python check.py` → `OK winquant` |
| C7 | 错误编号精确匹配，跳过型继续、致命型终止后入口仍可用 | `core/core.py:134`(40001)、`:147`(40002)、`:149`(40003)、`:154`(40004)、`:150-152`(40005 跳过)；优先级按 40001→40002→40003→40005→40004 顺序判定；致命终止后下一次调用状态干净（`core/core.py:130` 进入时清零位图） | `check.py` 第四节 8 组畸形输入逐码比对 + 「坏输入之后复算」 | `python check.py` → `OK winquant`（8 组 `ValueError(code)` 精确匹配，跳过型继续，终止后 `both(good, ...)` 复算通过） |

## 约定

- 只允许使用 Python 标准库；不允许引入第三方依赖。（实现仅用 `math` / `threading` / `heapq` / `itertools`）
- 验收命令：`cd q25_winquant && python check.py`（桩必须失败、参考实现必须通过）。
- 指标只认 `check.py` 与 `bench.py` 打印的原始输出，不接受口头结论。

## 最近一次验收原始输出

```
$ cd q25_winquant && python check.py
case=full events=4096 windows=8 skipped=0 alloc=0 ms=0.394 total=36.798989005415109 q90=10.285746414524715
case=sparse events=180 windows=40 skipped=0 alloc=0 ms=0.046 total=-32.454178126218764 q90=98.729752489667092
case=single events=120 windows=120 skipped=0 alloc=0 ms=0.081 total=-3.4166559830895471 q90=-3.4166559830895471
case=mixed events=619 windows=6 skipped=0 alloc=0 ms=0.067 total=10.349710012897308 q90=4.1786521218111528
case=replay events=624 windows=6 skipped=240 alloc=0 ms=0.044 total=18.997721787217664 q90=9.9613263078874681
case=numeric events=40 windows=4 skipped=0 alloc=0 ms=0.007 total=2e+150 q90=2e+150
bulk events=16384 events_per_s=10184437
done
OK winquant
```
