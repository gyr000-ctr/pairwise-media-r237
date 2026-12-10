use std::time::Instant;

use q25_colpack::{baseline, measure, scan, Code, Report, MAX_COUNT};

// ---- 造列（只给测试与基准脚本用） ----

fn column(width: usize, count: usize, scale: f64, mut value: impl FnMut(usize) -> u64) -> Vec<u8> {
    let mut out = Vec::with_capacity(24 + (count * width + 7) / 8);
    out.extend_from_slice(&(count as u32).to_le_bytes());
    out.extend_from_slice(&(width as u32).to_le_bytes());
    out.extend_from_slice(&0u32.to_le_bytes());
    out.extend_from_slice(&0u32.to_le_bytes());
    out.extend_from_slice(&scale.to_le_bytes());
    let need = (count * width + 7) / 8;
    let mut body = vec![0u8; need];
    for i in 0..count {
        let v = value(i);
        for b in 0..width {
            if (v >> b) & 1 == 1 {
                let bit = i * width + b;
                body[bit / 8] |= 1u8 << (bit % 8);
            }
        }
    }
    out.extend_from_slice(&body);
    out
}

fn xorshift(state: &mut u64) -> u64 {
    let mut x = *state;
    x ^= x << 13;
    x ^= x >> 7;
    x ^= x << 17;
    *state = x;
    x
}

fn close(a: f64, b: f64) -> bool {
    (a - b).abs() <= 1e-12 * a.abs().max(b.abs()).max(1e-300)
}

fn same(a: Report, b: Report, tag: &str) {
    assert_eq!(a.values, b.values, "{} 取值个数不一致", tag);
    assert_eq!(a.min, b.min, "{} 最小值不一致", tag);
    assert_eq!(a.max, b.max, "{} 最大值不一致", tag);
    assert_eq!(a.skipped, b.skipped, "{} 跳过字节数不一致", tag);
    assert!(close(a.total, b.total), "{} 合计 {} 与 {} 不一致", tag, a.total, b.total);
}

fn code_of(data: &[u8]) -> u32 {
    match scan(data) {
        Err(c) => c as u32,
        Ok(r) => panic!("期望报错，实际返回 {:?}", r),
    }
}

// ---- 一、空列与单值 ----

#[test]
fn empty_and_single() {
    let empty = column(8, 0, 2.0, |_i| 0);
    let got = scan(&empty).unwrap();
    assert_eq!(got.values, 0);
    assert_eq!(got.min, 0);
    assert_eq!(got.max, 0);
    assert_eq!(got.total, 0.0);
    let one = column(5, 1, 3.0, |_i| 17);
    let got = scan(&one).unwrap();
    assert_eq!(got.values, 1);
    assert_eq!(got.min, 17);
    assert_eq!(got.max, 17);
    assert!(close(got.total, 51.0), "单值合计 {}", got.total);
    same(got, baseline(&one).unwrap(), "单值");
}

// ---- 二、位宽矩阵 ----

#[test]
fn widths_cover_all() {
    for width in 1..=32usize {
        let mask: u64 = (1u64 << width) - 1;
        for count in [1usize, 7, 63, 64, 65, 1000] {
            let mut st = (width as u64 * 7919 + count as u64) | 1;
            let d = column(width, count, 0.5, |_i| xorshift(&mut st) & mask);
            same(scan(&d).unwrap(), baseline(&d).unwrap(), &format!("位宽 {} 个数 {}", width, count));
        }
    }
}

// ---- 三、全零与全满 ----

#[test]
fn all_zero_and_all_max() {
    for width in [1usize, 3, 8, 17, 32] {
        let mask: u64 = (1u64 << width) - 1;
        let zero = column(width, 777, 1.0, |_i| 0);
        let got = scan(&zero).unwrap();
        assert_eq!(got.values, 777);
        assert_eq!(got.min, 0);
        assert_eq!(got.max, 0);
        same(got, baseline(&zero).unwrap(), "全零");

        let full = column(width, 777, 1.0, |_i| mask);
        let got = scan(&full).unwrap();
        assert_eq!(got.min, mask);
        assert_eq!(got.max, mask);
        same(got, baseline(&full).unwrap(), "全满");
    }
}

// ---- 四、尾位忽略 ----

#[test]
fn padding_bits_are_ignored() {
    // 声明 13 个取值、位宽 5，共 65 位，落在 9 个字节里；最高 7 位的尾位必须忽略
    let mut d = column(5, 13, 1.0, |i| (i as u64) & 31);
    let need = (13 * 5 + 7) / 8;
    assert_eq!(need, 9);
    let last = 24 + need - 1;
    d[last] |= 0xFE;
    let got = scan(&d).unwrap();
    assert_eq!(got.values, 13);
    assert_eq!(got.max, 12);
    same(got, baseline(&d).unwrap(), "尾位");

    // 位宽 8 的整数倍边界
    let d8 = column(8, 300, 1.0, |i| (i as u64) & 255);
    same(scan(&d8).unwrap(), baseline(&d8).unwrap(), "位宽 8");
}

// ---- 五、错误码 ----

#[test]
fn error_codes_are_fixed_numbers() {
    assert_eq!(Code::CountTooLarge as u32, 40001);
    assert_eq!(Code::HeaderTooShort as u32, 40002);
    assert_eq!(Code::BadWidth as u32, 40003);
    assert_eq!(Code::FlagsNotZero as u32, 40004);
    assert_eq!(Code::ReservedNotZero as u32, 40005);
    assert_eq!(Code::PayloadTooShort as u32, 40006);

    assert_eq!(code_of(&[]), 40002);
    assert_eq!(code_of(&[0u8; 23]), 40002);

    let good = column(8, 16, 1.0, |i| i as u64);
    let mut over = good.clone();
    over[0..4].copy_from_slice(&((MAX_COUNT as u32) + 1).to_le_bytes());
    assert_eq!(code_of(&over), 40001);

    let mut w0 = good.clone();
    w0[4..8].copy_from_slice(&0u32.to_le_bytes());
    assert_eq!(code_of(&w0), 40003);

    let mut w33 = good.clone();
    w33[4..8].copy_from_slice(&33u32.to_le_bytes());
    assert_eq!(code_of(&w33), 40003);

    let mut flags = good.clone();
    flags[8] = 1;
    assert_eq!(code_of(&flags), 40004);

    let mut res = good.clone();
    res[12] = 1;
    assert_eq!(code_of(&res), 40005);

    let short = &good[..good.len() - 1];
    assert_eq!(code_of(short), 40006);

    // 坏块之后同一入口仍可用
    assert_eq!(scan(&good).unwrap().values, 16);
}

// ---- 六、精度 ----

#[test]
fn precision_on_pathological_scales() {
    // 极大尺度 + 最大位宽：逐值乘尺度后相加需要补偿，否则尾数全被吃掉
    let count = 65536usize;
    for scale in [1e150f64, 5e-324, 1e-300, -3.5e120] {
        let mask = u32::MAX as u64;
        let mut st = 12345u64;
        let d = column(32, count, scale, |_i| xorshift(&mut st) & mask);
        let got = scan(&d).unwrap();
        let mut exact: u128 = 0;
        let mut st2 = 12345u64;
        for _ in 0..count {
            exact += (xorshift(&mut st2) & mask) as u128;
        }
        let want = (exact as f64) * scale;
        assert_eq!(got.values, count as u64);
        assert!(close(got.total, want), "尺度 {} 合计 {} 与精确参照 {} 不一致", scale, got.total, want);
        same(got, baseline(&d).unwrap(), &format!("尺度 {}", scale));
    }
}

// ---- 七、资源：单次调用零堆分配 ----

#[test]
fn zero_heap_allocation() {
    let small = column(13, 4096, 1.0, |i| i as u64);
    let big = column(13, 1 << 20, 1.0, |i| i as u64);
    let (r0, m0) = measure(|| scan(&small).unwrap());
    assert_eq!(r0.values, 4096);
    assert_eq!(m0.allocs, 0, "小列堆分配次数 {} 不是 0", m0.allocs);
    assert_eq!(m0.peak, 0, "小列分配峰值 {} 不是 0", m0.peak);
    let (r1, m1) = measure(|| scan(&big).unwrap());
    assert_eq!(r1.values, 1 << 20);
    assert_eq!(m1.allocs, 0, "大列堆分配次数 {} 不是 0", m1.allocs);
    assert_eq!(m1.peak, 0, "大列分配峰值 {} 不是 0", m1.peak);
}

// ---- 八、吞吐：同一份列数据上比现状实现快 20 倍以上 ----

#[test]
fn speedup_over_baseline() {
    let d = column(17, 1 << 20, 0.25, |i| (i as u64 * 2654435761) & 0x1FFFF);
    let t0 = Instant::now();
    let base = baseline(&d).unwrap();
    let tb = t0.elapsed().as_secs_f64();
    let mut tn = f64::INFINITY;
    let mut got = Report { values: 0, min: 0, max: 0, skipped: 0, total: 0.0 };
    for _ in 0..3 {
        let t0 = Instant::now();
        got = scan(&d).unwrap();
        let dt = t0.elapsed().as_secs_f64();
        if dt < tn {
            tn = dt;
        }
    }
    same(got, base, "性能档");
    assert!(got.values > 1000, "性能档取值太少");
    let ratio = tb / tn.max(1e-9);
    assert!(
        ratio >= 20.0,
        "加速比 {:.2}x 未到 20x（现状 {:.3} ms，当前 {:.3} ms）",
        ratio,
        tb * 1e3,
        tn * 1e3
    );
}

// ---- 九、规模矩阵：约 4 KB / 1 MB / 4 MB 三档 ----

#[test]
fn size_matrix() {
    for (name, width, count) in [
        ("4KB", 16usize, 2048usize),
        ("1MB", 16, 524_288),
        ("4MB", 32, 1_048_576),
    ] {
        let d = column(width, count, 0.5, |i| (i as u64 * 3) & 0xFFFF);
        let t0 = Instant::now();
        let (rep, mem) = measure(|| scan(&d).unwrap());
        let dt = t0.elapsed().as_secs_f64();
        assert_eq!(rep.values, count as u64, "{} 档取值个数不对", name);
        assert_eq!(mem.allocs, 0, "{} 档堆分配次数 {} 不是 0", name, mem.allocs);
        assert_eq!(mem.peak, 0, "{} 档分配峰值 {} 不是 0", name, mem.peak);
        assert!(dt < 0.05, "{} 档单次调用耗时 {:.3} ms 过长", name, dt * 1e3);
        assert_eq!(rep.min, 0, "{} 档最小值不对", name);
        let want_max = std::cmp::min(65535, 3 * (count as u64 - 1));
        assert_eq!(rep.max, want_max, "{} 档最大值不对", name);
        assert!(rep.total.is_finite(), "{} 档合计不是有限值", name);
        println!(
            "{} bytes={} values={} rate={:.3} Gvalue/s allocs={} peak={}",
            name,
            d.len(),
            rep.values,
            (count as f64 / dt) / 1e9,
            mem.allocs,
            mem.peak
        );
    }
}

// ---- 十、尾部多余字节与反复交错重放 ----

#[test]
fn tail_bytes_ignored_and_replay() {
    let base = column(11, 5000, 0.75, |i| (i as u64 * 37) & 0x7FF);
    let want = scan(&base).unwrap();
    for extra in [1usize, 2, 3, 5, 7] {
        let mut d = base.clone();
        d.extend(std::iter::repeat(0xABu8).take(extra));
        let got = scan(&d).unwrap();
        assert_eq!(got.values, want.values, "尾部 {} 字节后取值个数变了", extra);
        assert_eq!(got.min, want.min);
        assert_eq!(got.max, want.max);
        assert!(close(got.total, want.total), "尾部 {} 字节后合计变了", extra);
        assert_eq!(got.skipped, extra as u64, "尾部 {} 字节的跳过计数不对", extra);
    }
    // 反复交错重放：与其它列穿插调用后结果不变
    let other = column(7, 321, 1.5, |i| (i as u64) & 0x7F);
    let mut first = Some(want);
    for _ in 0..3 {
        let _ = scan(&other).unwrap();
        let got = scan(&base).unwrap();
        same(got, first.unwrap(), "交错重放");
        first = Some(got);
    }
}

// ---- 十一、并发 ----

#[test]
fn concurrent_matches_single() {
    let blocks: Vec<Vec<u8>> = (0..4u64)
        .map(|k| column(19, 1 << 16, 0.25 + k as f64, |i| (i as u64 * 7 + k) & 0x7FFFF))
        .collect();
    let single: Vec<Report> = blocks.iter().map(|d| scan(d).unwrap()).collect();
    let results: Vec<Vec<Report>> = std::thread::scope(|s| {
        let mut handles = Vec::new();
        for k in 0..8usize {
            let blocks = &blocks;
            handles.push(s.spawn(move || {
                let mut got = Vec::new();
                for r in 0..2 {
                    got.push(scan(&blocks[(k + r) % blocks.len()]).unwrap());
                }
                got
            }));
        }
        handles.into_iter().map(|h| h.join().expect("线程 panic")).collect()
    });
    for (k, got) in results.into_iter().enumerate() {
        for (r, rep) in got.iter().enumerate() {
            same(*rep, single[(k + r) % single.len()], &format!("线程 {}", k));
        }
    }
    for (d, exp) in blocks.iter().zip(single.iter()) {
        same(scan(d).unwrap(), *exp, "并发后复算");
    }
}
