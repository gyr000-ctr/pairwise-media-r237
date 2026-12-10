# 约束核对表：q25_framestream

每条约束都必须能追到代码位置、对应测试与一次运行输出；缺任一项即视为该约束未完成。
**改动检查脚本或测试即视为对应约束未完成（改检查脚本 = 约束未完成）。**

| # | 约束 | 代码位置 | 对应测试 | 运行输出（命令 + 原始行） |
|---|---|---|---|---|
| C1 | 三种版本与混排流在整块/逐字节/两字节/随机 1000 组切分下五项输出一致 | `core/core.py:66` `process()` 状态机 + `core/core.py:138` 分片驱动 | `check.py` 一、四（whole/byte/pairs/random2/5/23/1000，v1/v2/v3/mixed/wide/long） | `python check.py` → `OK framestream`；差分 13632 组 `MISMATCH=0` |
| C2 | 短流枚举全部两个切点（版本、来源编号、长度、校验和、载荷中间）结果一致 | `core/core.py:87` 头部未到齐即 `break` 等后续片；`core/core.py:144-160` 有界暂存/压实 | `check.py` 二（tiny 流全部 (i,j) 切点） | `python check.py` → `OK framestream` |
| C3 | 跳过型丢弃后帧数/跳过数与只读参照一致，尾部残帧静默丢弃且已消费字节自报一致 | `core/core.py:99-114`（40005/40004 跳过继续）、`core/core.py:78` 残帧闸、`core/core.py:140` consumed 累计 | `check.py` 六（跳过型 n=3/skipped=2）、七（任意前缀截断）、八（bytes/frames 自报） | `python check.py` → `OK framestream`；八档输出 `bytes_ok=True frames_ok=True` |
| C4 | 4 KB / 1 MB / 4 MB 三档新增内存峰值与暂存峰值 ≤4 KB | `core/core.py:64` 单帧有界 staging（上限 2059B）+ `core/core.py:146` memoryview 零拷贝 | `check.py` 八（tracemalloc 三档） | 4KB/1MB/4MB `traced_peak=1669/1533/1781`，`staging_peak=456/256/504`，均 ≤4096 |
| C5 | 吞吐 ≥ 只读参照的 20 倍，规模放大 10 倍每字节耗时上升 ≤10% | `core/core.py:144-152` 零拷贝快速路径（无残帧不进 staging） | `check.py` 九（best_pair / per_unit_pair） | `speedup 56.3x (need >=20)`；每字节 0.41ns→0.40ns，`rise=-4.24% (need <=10%)` |
| C6 | 病态数值与高精度参照差 ≤1e-12；8 线程并发结果一致 | `core/core.py:128-134` 复刻参照 Kahan 补偿求和；`core/core.py:53-64` 调用级局部状态 + `core/core.py:170` 加锁统计 | `check.py` 五（numeric）、十（8 线程 Barrier） | `numeric value delta = 0.000e+00`；`8-thread consistency: OK`；`python check.py` → `OK framestream` |
| C7 | 错误编号精确匹配，跳过型继续、致命型终止后入口仍可用 | `core/core.py:84` 40001、`:91` 40002、`:119` 40003、`:114` 40004、`:105` 40005（优先级 40001→40002→40005→40004→40003） | `check.py` 六（7 组畸形 ×整块/逐字节，校验唯一错误码；坏帧后复算） | `python check.py` → `OK framestream`（畸形帧均抛 `ValueError(对应编号)`，随后复算通过） |

## 约定

- 只允许使用 Python 标准库；不允许引入第三方依赖。
- 验收命令：`cd q25_framestream && python check.py`（桩必须失败、参考实现必须通过）。
- 指标只认 `check.py` 与 `bench.py` 打印的原始输出，不接受口头结论。
