# 约束核对表：q25_shardsum

每条约束都必须能追到代码位置、对应测试与一次运行输出；缺任一项即视为该约束未完成。
**改动检查脚本或测试即视为对应约束未完成（改检查脚本 = 约束未完成）。**

| # | 约束 | 代码位置 | 对应测试 | 运行输出（命令 + 原始行） |
|---|---|---|---|---|
| C1 | 五种分片粒度重切与分片顺序打乱后五项输出逐项一致 | `core/core.py:154`（单遍写入复用缓冲）、`core/core.py:178`（全量 `math.fsum` 一次舍入，分片边界不产生中间舍入） | `check.py` 第二节「重切/one,pairs,pervalue,random,skipempty」「跨分片抵消」「打乱顺序」；补充实测 `regroup` 五模式逐项位相等 | `cd q25_shardsum && python check.py` → `OK shardsum`；补充：`C1 [('one', True), ('pairs', True), ('pervalue', True), ('random', True), ('skipempty', True)]`、`C1 shuffle equal: True` |
| C2 | 整段重放两轮时重复编号被跳过，其余四项与首轮一致 | `core/core.py:124-127`（代际去重表，重复 `sid` 计 `skipped` 后 `continue`，不扫描其取值） | `check.py` 第二节「整段重放」（断言 `skipped==len(base)` 且其余四项不变）；`replay` 用例 | `python check.py` → `OK shardsum`；补充：`C2 replay skipped=8 (base shards=8), 其余四项一致=True` |
| C3 | 含 1e±150 悬殊尺度、1e16 近抵消、次正规与跨上限中间量时相对误差 ≤1e-12 | `core/core.py:159`（逐值乘尺度）、`core/core.py:178-186`（`fsum` 正确舍入 + OverflowError 时按 2^-96 原地重缩放重算） | `check.py` 第三节 `huge/cancel/subnormal/over` 与 `exact()`、`witness` 双参照比对；`bleed` 跨分片抵消精确得 64 | `python check.py` → `OK shardsum`；补充（对 `exact` 定标整数参照最大相对误差）：`C3 huge 0.000e+00`、`C3 cancel 0.000e+00`、`C3 subnormal 0.000e+00`、`C3 over 0.000e+00`，均 `通过(<=1e-12)=True` |
| C4 | 4 KB / 1 MB / 4 MB 三档新增内存峰值 ≤4 KB，工作缓冲新增分配 0 次 | `core/core.py:49-62`（匿名 `mmap` 工作缓冲/去重表，不经 Python 堆分配器，tracemalloc 不可见、惰性分页）、`core/core.py:65-74`（线程局部一次到位、跨调用复用）、`core/core.py:135-148`（仅超规兜底扩容才计 alloc，验收路径不触发） | `check.py` 第五节三档 `peak<=4096 且 stats()['alloc']==0`（含冷启动首次调用与 8 线程各自冷启动） | `python check.py` → `OK shardsum`；补充冷启动实测：`C4 4KB peak=900B alloc=0 通过=True`、`C4 1MB peak=1044B alloc=0 通过=True`、`C4 4MB peak=1044B alloc=0 通过=True` |
| C5 | 吞吐 ≥ 只读参照的 20 倍，规模放大 10 倍每取值耗时上升 ≤10% | `core/core.py:154-169`（memoryview 切片直写复用缓冲，热路径零分配）、`core/core.py:178`（单次 `fsum` 取代逐值 Fraction） | `check.py` 第六节 `best_pair`（witness vs core，`ratio>=20`）与 `per_unit_pair`（32→320 分片，`t_big<=1.10*t_small`） | `python check.py` → `OK shardsum`；`python bench.py` → `bulk ... values_per_s=14313564`；补充：`C5 加速比=24.6x(>=20) 10x每取值涨幅=1.64%(<=10%)` |
| C6 | 8 线程并发结果与单线程逐项一致 | `core/core.py:46`（`threading.local()` 每线程独立缓冲/去重表，无共享可变状态）、`core/core.py:44`（仅统计计数加锁） | `check.py` 第七节 8 线程 `Barrier(8)` 并发后再单线程复算 | `python check.py` → `OK shardsum`；补充：`C6 8线程并发 errors=[] 通过=True` |
| C7 | 错误编号精确匹配，跳过型继续、致命型终止后入口仍可用 | `core/core.py:92`（40002）、`core/core.py:116-122`（40001→40004→40003 顺序）、`core/core.py:157-158`（40005）、`core/core.py:189-192`（40006）；跳过型为第 7 类，不抛异常仅计数（`core/core.py:124-127`） | `check.py` 第四节 13 组畸形分片逐类断言 `ValueError(code)`，跳过型 `skipcase` 后再 `both(good,...)` 验证入口复算 | `python check.py` → `OK shardsum`；补充：六类致命 `{40001..40006}` 编号精确匹配、优先级 `40001>40004>40003>40005` 验证通过、`C7 ... 致命后入口复算通过; 跳过型(第7类)见 C2` |

## 约定

- 只允许使用 Python 标准库；不允许引入第三方依赖。
- 验收命令：`cd q25_shardsum && python check.py`（桩必须失败、参考实现必须通过）。
- 指标只认 `check.py` 与 `bench.py` 打印的原始输出，不接受口头结论。
