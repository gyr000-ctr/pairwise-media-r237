# 约束核对表：q25_colpack

每条约束都必须能追到代码位置、对应测试与一次运行输出；缺任一项即视为该约束未完成。
**改动检查脚本或测试即视为对应约束未完成（改检查脚本 = 约束未完成）。**

> 本次交付只修改了实现文件 `src/lib.rs`（把 `scan` 的 `todo!()` 替换为零分配流式解包）与本核对表；
> `tests/spec.rs`、`src/bin/bench.rs`、`Cargo.toml` 均未改动（`git diff --name-only -- q25_colpack/tests q25_colpack/src/bin q25_colpack/Cargo.toml` 输出为空）。
> 环境：WSL2 Ubuntu-26.04 / Linux 6.18，AMD Ryzen 7 9700X（x86_64），`rustc/cargo 1.99.1`（`~/.cargo/bin`），仅标准库、`--offline` 构建。
> 原始日志存档：`evidence/final_cargo_test_q.log`、`evidence/final_size_matrix.log`、`evidence/final_bench.log`、`evidence/verify_reservoir.log`（仓库外独立 Rust 宿主 `/home/gyr/scratch_colpack_verify` 链接本 crate 的全量取证）。

| # | 约束 | 代码位置 | 对应测试 | 运行输出（命令 + 原始行） |
|---|---|---|---|---|
| C1 | 位宽 1..32、取值个数 0/1/对齐与未对齐、全零与全满都与现状实现逐项一致 | `src/lib.rs:215-302`（`scan`）；头部字段解析 `:220-226`；位宽掩码 `:251`；低位在前蓄水池解码 `:262-285`（按 `count` 精确切值，末字节填充位随 `seen==count` 停止而丢弃）；0 值契约 `:287-292`。只读参照 `baseline` 未改：`src/lib.rs:157-198` | `tests/spec.rs:60 empty_and_single`（0/1 值）、`:79 widths_cover_all`（宽 1..=32 × 个数 1/7/63/64/65/1000，覆盖对齐与未对齐）、`:93 all_zero_and_all_max`（宽 1/3/8/17/32 全零/全满）、`:114 padding_bits_are_ignored`（尾位 `0xFE` 污染 + 宽 8 边界） | `cargo test --release --offline -q` → `running 11 tests` / `...........` / `test result: ok. 11 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.13s`（exit 0，`evidence/final_cargo_test_q.log`）。独立矩阵取证：`cargo run --release --offline --bin verify`（scratch 宿主）→ `[A] OK: 3768 个用例全部与 baseline/精确参照一致, 最大相对偏差 0.000e0`（含 32 宽 × 24 个数档 × 5 图案 × 15 尺度 × 尾部/尾位污染，外加 3000 随机 fuzz，`evidence/verify_reservoir.log`） |
| C2 | 同一份列数据上比现状实现快 20 倍以上 | 同一零分配流式内核：单遍逐字节喂入 u64 位蓄水池、每值 O(1) 切分，无 `flat` 位表、无 `Vec<Vec<u8>>` 行表、无百万次行分配（对照慢路径即 `baseline` `src/lib.rs:160-190`，保持只读未改） | `tests/spec.rs:215 speedup_over_baseline`（baseline 计时 1 次、scan 3 次取最小，断言 `ratio >= 20.0`）；`src/bin/bench.rs` 官方基准 | `cargo run --release --offline --bin bench` → `colpack bytes=2228248 values=1048576 base_ms=57.831 scan_ms=1.218 ns_per_value=1.16` / `colpack ratio=47.49x peak_extra=0 B allocs=0 total=1.71896822710000000e10 min=0 max=131071`（`evidence/final_bench.log`，ratio=47.49x ≥ 20）。测试内同档连续 6 次单跑 `speedup_over_baseline` 均 `test result: ok. 1 passed`。独立交错 A/B（各 5 轮取最小）：`[G] base_best=58.584 ms scan_best=1.210 ms ratio=48.42x ns/val=1.15` |
| C3 | 单次调用堆分配次数为 0、分配峰值 0 字节，且不随输入增长 | `scan` 全函数仅用栈上数组/标量/切片迭代，无 `Vec/String/Box/format!/println!`；所有统计为标量累加。分配观测沿用既有全局分配器与记账（未改）：`src/lib.rs:7-66`（`Tracker`）、`measure` `:76-84` | `tests/spec.rs:199 zero_heap_allocation`（宽 13、4096 与 `1<<20` 两档分别 `measure`，断言 `m0.allocs==0 && m0.peak==0`）；`:245 size_matrix` 三档均断言 `mem.allocs==0 && mem.peak==0` | `cargo test --release --offline --test spec -- --nocapture` → `4KB bytes=4120 values=2048 rate=0.868 Gvalue/s allocs=0 peak=0`、`1MB bytes=1048600 values=524288 rate=0.849 Gvalue/s allocs=0 peak=0`、`4MB bytes=4194328 values=1048576 rate=0.540 Gvalue/s allocs=0 peak=0`（`evidence/final_size_matrix.log`）。bench 行 `peak_extra=0 B allocs=0`；独立取证 `[C1] 零分配 OK: 4096 与 1048576 取值 allocs=0 peak=0B`。三档单次最佳耗时（独立 9 次取 min）：`4KB best=0.002 ms`、`1MB best=0.573 ms`、`4MB best=1.734 ms`，均 ≪ 50 ms |
| C4 | 极大尺度、次正规尺度与最大位宽下与精确整数参照相差不超过 1e-12 | 整数精确求和 `sum:u64`（`src/lib.rs:259,270`）：合法输入 `count≤2^20`、`v≤2^32-1` ⇒ `S≤2^52-2^20<2^53`，f64 可精确表示；加权合计 `src/lib.rs:293` `(sum as f64) * scale`，与测试中 `(exact:u128 as f64) * scale` 运算序列一致，天然规避逐值乘尺度的尾数吞噬与 Kahan 漂移 | `tests/spec.rs:176 precision_on_pathological_scales`（宽 32、65536 值，尺度 `1e150 / 5e-324 / 1e-300 / -3.5e120`，对 u128 精确参照 `close` 容差 1e-12，并 `same(got, baseline)`） | 验收 11 tests 全过（含该测试）。独立高精度取证（另加 `1e290 / 1e-320 / -5e-324 / 1e140`）逐尺度打印 `rel=0.000e0` 且 `assert_eq!(got.total.to_bits(), want.to_bits())` 位一致：`[E] scale=  1.000e150 ... rel=0.000e0`、`[E] scale=  4.941e-324 total=6.94748432358983818e-310 exact=... rel=0.000e0`、`[E] scale= -4.941e-324 ... rel=0.000e0`、`[E] OK: 全部极端尺度相对偏差 <= 1e-12 且与精确参照位一致` |
| C5 | 头部不足 / 取值个数超限 / 位宽越界 / 标志非零 / 保留非零 / 载荷不足各返回唯一错误码，不 panic | 固定编号枚举 `src/lib.rs:88-103`：`CountTooLarge=40001`、`HeaderTooShort=40002`、`BadWidth=40003`、`FlagsNotZero=40004`、`ReservedNotZero=40005`、`PayloadTooShort=40006`。`scan` 校验顺序与只读 `header`（`:116-144`）逐行同序：长度 `:217-219` → 个数 `:229-231` → 标志 `:232-234` → 保留 `:235-237` → 位宽 `:238-240` → 载荷 `:241-245`；所有切片在长度校验之后构造，无越界/`unwrap` 路径，错误一律 `Err(Code)` 返回 | `tests/spec.rs:134 error_codes_are_fixed_numbers`（六个判别值断言；`[]` 与 23 字节→40002；count=MAX+1→40001；width 0/33→40003；flags[8]=1→40004；reserved[12]=1→40005；截 1 字节→40006；坏块后同入口仍返回 16 值） | 验收 11 tests 全过。独立编号 parity：`[B] OK: 34 个定向编号用例 + 20000 次 fuzz，错误分类与 baseline 完全一致，无 panic`（含组合优先级 count>flags>reserved>width>payload、2 万次随机/变异缓冲区，`scan` 与 `baseline` 的 `Code as u32` 逐一相等） |
| C6 | 载荷尾部多余字节按跳过型忽略并计数，反复交错重放结果一致 | 跳过计数 `src/lib.rs:247-249`：`need=ceil(count*width/8)`，`body=&data[24..24+need]`，`skipped=(data.len()-24-need)`；尾部字节与末字节填充位都不进入统计。`scan` 是纯函数：无 static 可变状态、无线程局部结果，同一份 `&[u8]` 任意次/任意穿插调用结果相同（第七类“跳过型”即此 `skipped` 口径，不占 Err 编号；六致命编号见 C5，七类各有固定口径） | `tests/spec.rs:114 padding_bits_are_ignored`；`:278 tail_bytes_ignored_and_replay`（base 宽 11/5000 值；追加 1/2/3/5/7 个 `0xAB`，断言 `skipped==extra` 且 values/min/max/total 不变；与宽 7/321 值列穿插 3 轮后 `same`） | 验收 11 tests 全过。独立取证：`[F] OK: 8 档尾部计数与 20 轮交错重放结果恒定`（尾部档位 1/2/3/5/7/11/64/1000；每轮穿插 `other` 的 `scan` 与 `baseline`，报告逐字段相等） |
| C7 | 8 线程并发无数据竞争且与单线程一致 | `scan` 只通过共享 `&[u8]` 只读访问输入，全部可变状态为栈上局部变量；crate 内无 `static mut`/全局可变缓存；观测用 `thread_local!` 记账且 scan 路径不触发分配。天然 `Sync`/可并发 | `tests/spec.rs:305 concurrent_matches_single`（4 个列块、8 线程各跑 2 轮轮转块，`std::thread::scope` join 后逐报告 `same`，再对 4 块并发后复算） | 验收 `test result: ok. 11 passed ... finished in 0.13s`（含并发用例）。独立加码：`[D] OK: 8 线程 x8 轮 4 列 + 16 线程同压 4MB，结果与单线程逐位一致`（16 线程同时扫描宽 32/1048576 值 4MB 列，`assert_eq!(h.join().unwrap(), exp_big)`） |

## 任务书额外性能门槛（spec 未逐条断言，独立取证存档）

- **三档单次 ≤ 50 ms**：官方 `size_matrix` 内计时（含 `measure` 记账）通过 `<0.05` 断言；独立 9 次取 min 为 4 KB 0.002 ms / 1 MB 0.573 ms / 4 MB 1.734 ms（`evidence/verify_reservoir.log` C2）。
- **规模放大 10 倍后每取值耗时涨幅 ≤ 10%**（交错计时、各 9 次取最小、结果 `black_box` 防 DCE）：
  - 宽 16，65,536 → 655,360 值：1.100 → 1.089 ns/值，涨幅 **−1.00%**；
  - 宽 32，100,000 → 1,000,000 值：1.634 → 1.639 ns/值，涨幅 **+0.31%**；
  - 宽 13，100,000 → 1,000,000 值：1.011 → 0.994 ns/值，涨幅 **−1.71%**。
  （`evidence/verify_reservoir.log` C3；均满足 ≤10%。）
- **Rust 宿主链接**：交付物即标准 Rust 库 crate（`src/lib.rs`，默认 rlib），仓库内 `tests/spec.rs` 作为 Rust 宿主经 `use q25_colpack::{...}` 链接并通过；仓库外独立宿主 `/home/gyr/scratch_colpack_verify` 以 `path = ".../q25_colpack"` 依赖同一 rlib，完成上述全部取证。无第三方依赖、`Cargo.toml` 未加依赖，`cargo test --release --offline` 全程离线。

## 复现命令

```bash
export PATH="$HOME/.cargo/bin:$PATH"   # 非交互 shell 下 rustup/cargo 所在位置
cd /home/gyr/feedback/uid79570/q25_colpack
cargo test --release --offline -q                 # 验收（功能 + 精度 + 资源 + 边界 + 性能 + 并发）
cargo test --release --offline --test spec -- --nocapture   # 三档吞吐原始行
cargo run --release --offline --bin bench         # 加速比 / 分配 / ns-per-value
# 独立全量取证（仓库外 scratch 宿主，日志已复制到 evidence/verify_reservoir.log）：
cd /home/gyr/scratch_colpack_verify && cargo run --release --offline
```

## 约定

- 只允许使用标准库，不引入第三方 crate，离线构建。
- 验收命令：`cd q25_colpack && cargo test --release --offline -q`（本次运行 exit 0，11/11 通过）。
- 指标只认测试与 `bench` 打印的原始输出，不接受口头结论；原始输出见 `evidence/`。
