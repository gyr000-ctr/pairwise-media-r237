//! 列式位打包解包：现状实现与待提速的高频调用段入口。
//!
//! 头 24 字节（全部小端）：取值个数 u32、位宽 u32、标志 u32、保留字段 u32、尺度 f64。
//! 载荷：每个取值 width 位，低位在前连续打包；最后一个字节里超出取值个数的尾位忽略。
//! 尾部多余字节属于跳过型，忽略并计入 skipped。

use std::alloc::{GlobalAlloc, Layout, System};
use std::cell::Cell;

// ---- 堆分配观测：记录本线程的新增峰值与分配次数 ----

thread_local! {
    static LIVE: Cell<isize> = const { Cell::new(0) };
    static PEAK: Cell<isize> = const { Cell::new(0) };
    static ALLOCS: Cell<u64> = const { Cell::new(0) };
}

pub struct Tracker;

unsafe impl GlobalAlloc for Tracker {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        let p = System.alloc(layout);
        if !p.is_null() {
            count();
            bump(layout.size() as isize);
        }
        p
    }

    unsafe fn dealloc(&self, ptr: *mut u8, layout: Layout) {
        System.dealloc(ptr, layout);
        shrink(layout.size() as isize);
    }

    unsafe fn realloc(&self, ptr: *mut u8, layout: Layout, new_size: usize) -> *mut u8 {
        let p = System.realloc(ptr, layout, new_size);
        if !p.is_null() {
            count();
            bump(new_size as isize - layout.size() as isize);
        }
        p
    }
}

fn count() {
    let _ = ALLOCS.try_with(|c| c.set(c.get() + 1));
}

fn bump(d: isize) {
    let _ = LIVE.try_with(|live| {
        let n = live.get() + d;
        live.set(n);
        let _ = PEAK.try_with(|peak| {
            if n > peak.get() {
                peak.set(n);
            }
        });
    });
}

fn shrink(d: isize) {
    let _ = LIVE.try_with(|live| live.set(live.get() - d));
}

#[global_allocator]
static GLOBAL: Tracker = Tracker;

/// 一次调用的分配记账。
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Mem {
    pub peak: usize,
    pub allocs: u64,
}

/// 在闭包执行期间记录本线程的新增分配峰值与分配次数。
pub fn measure<R>(f: impl FnOnce() -> R) -> (R, Mem) {
    let base = LIVE.with(|c| c.get());
    PEAK.with(|p| p.set(base));
    ALLOCS.with(|c| c.set(0));
    let r = f();
    let peak = PEAK.with(|p| p.get());
    let allocs = ALLOCS.with(|c| c.get());
    (r, Mem { peak: (peak - base).max(0) as usize, allocs })
}

// ---- 错误码 ----

#[repr(u32)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Code {
    /// 头部声明的取值个数超过 1048576。
    CountTooLarge = 40001,
    /// 头部不足 24 字节。
    HeaderTooShort = 40002,
    /// 位宽不在 1..=32。
    BadWidth = 40003,
    /// 标志字段非零。
    FlagsNotZero = 40004,
    /// 保留字段非零。
    ReservedNotZero = 40005,
    /// 载荷字节数少于声明所需。
    PayloadTooShort = 40006,
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Report {
    pub values: u64,
    pub min: u64,
    pub max: u64,
    pub skipped: u64,
    pub total: f64,
}

pub const MAX_COUNT: usize = 1_048_576;

fn header(data: &[u8]) -> Result<(usize, usize, f64, usize), Code> {
    if data.len() < 24 {
        return Err(Code::HeaderTooShort);
    }
    let count = u32::from_le_bytes([data[0], data[1], data[2], data[3]]) as usize;
    let width = u32::from_le_bytes([data[4], data[5], data[6], data[7]]) as usize;
    let flags = u32::from_le_bytes([data[8], data[9], data[10], data[11]]);
    let reserved = u32::from_le_bytes([data[12], data[13], data[14], data[15]]);
    let scale = f64::from_le_bytes([
        data[16], data[17], data[18], data[19], data[20], data[21], data[22], data[23],
    ]);
    if count > MAX_COUNT {
        return Err(Code::CountTooLarge);
    }
    if flags != 0 {
        return Err(Code::FlagsNotZero);
    }
    if reserved != 0 {
        return Err(Code::ReservedNotZero);
    }
    if width < 1 || width > 32 {
        return Err(Code::BadWidth);
    }
    let need = (count * width + 7) / 8;
    if data.len() - 24 < need {
        return Err(Code::PayloadTooShort);
    }
    Ok((count, width, scale, need))
}

fn kahan(acc: &mut f64, comp: &mut f64, x: f64) {
    let t = *acc + x;
    if acc.abs() >= x.abs() {
        *comp += (*acc - t) + x;
    } else {
        *comp += (x - t) + *acc;
    }
    *acc = t;
}

/// 现状实现：先把载荷逐位展开成一张表，再逐值铺成一行一行的二维表，最后整表求和。
pub fn baseline(data: &[u8]) -> Result<Report, Code> {
    let (count, width, scale, need) = header(data)?;
    let body = &data[24..24 + need];
    let mut flat: Vec<u8> = Vec::with_capacity(count * width);
    for bit in 0..count * width {
        flat.push((body[bit / 8] >> (bit % 8)) & 1);
    }
    let mut grid: Vec<Vec<u8>> = Vec::with_capacity(count);
    for i in 0..count {
        let mut row: Vec<u8> = Vec::with_capacity(width);
        for b in 0..width {
            row.push(flat[i * width + b]);
        }
        grid.push(row);
    }
    let mut values = 0u64;
    let mut minv = 0u64;
    let mut maxv = 0u64;
    let mut total = 0.0f64;
    let mut comp = 0.0f64;
    for row in grid.iter() {
        let mut v: u64 = 0;
        for (b, bit) in row.iter().enumerate() {
            v |= (*bit as u64) << b;
        }
        if values == 0 || v < minv {
            minv = v;
        }
        if values == 0 || v > maxv {
            maxv = v;
        }
        values += 1;
        kahan(&mut total, &mut comp, (v as f64) * scale);
    }
    Ok(Report {
        values,
        min: minv,
        max: maxv,
        skipped: (data.len() - 24 - need) as u64,
        total: total + comp,
    })
}

// ---- 待实现 ----

/// 返回取值个数、最小值、最大值、跳过字节数与加权合计；错误码见 Code。
/// 取值个数为 0 时 min/max/total 均为 0。
///
/// 解码核心是一个低位在前的位蓄水池：`acc` 的低 `nbits` 位保存尚未消费的流位，
/// 每读入一个载荷字节就拼到 `nbits` 之上，随后按位宽切出取值。不变量保证
/// 拼入新字节前 `nbits < width <= 32`，故 `byte << nbits` 与 `acc` 始终落在
/// u64 内，且迭代器逐字节消费 `body`，所有访问都由切片长度保证、不会越界。
///
/// 合计采用精确整数求和后再乘尺度：合法输入下
/// `count <= 1_048_576 = 2^20`、`v <= 2^32 - 1`，故整数和
/// `S <= 2^52 - 2^20 < 2^53`，可被 f64 精确表示；`(S as f64) * scale`
/// 与“u128 精确整数参照再乘尺度”的运算序列完全一致（含次正规尺度），
/// 同时与现状 Kahan 逐值加权结果在 1e-12 容差内一致。
pub fn scan(data: &[u8]) -> Result<Report, Code> {
    // 1) 头部必须满 24 字节（最先判定，空切片与 23 字节均为 40002）。
    if data.len() < 24 {
        return Err(Code::HeaderTooShort);
    }
    let count = u32::from_le_bytes([data[0], data[1], data[2], data[3]]) as usize;
    let width = u32::from_le_bytes([data[4], data[5], data[6], data[7]]) as usize;
    let flags = u32::from_le_bytes([data[8], data[9], data[10], data[11]]);
    let reserved = u32::from_le_bytes([data[12], data[13], data[14], data[15]]);
    let scale = f64::from_le_bytes([
        data[16], data[17], data[18], data[19], data[20], data[21], data[22], data[23],
    ]);

    // 2) 六类致命校验，顺序与只读参照 header() 完全一致，各自返回固定编号。
    if count > MAX_COUNT {
        return Err(Code::CountTooLarge); // 40001
    }
    if flags != 0 {
        return Err(Code::FlagsNotZero); // 40004
    }
    if reserved != 0 {
        return Err(Code::ReservedNotZero); // 40005
    }
    if width < 1 || width > 32 {
        return Err(Code::BadWidth); // 40003
    }
    let need = (count * width + 7) / 8;
    let payload_len = data.len() - 24; // 头部已校验，不会下溢
    if payload_len < need {
        return Err(Code::PayloadTooShort); // 40006
    }

    // 3) 前 need 字节是声明载荷；其后全部字节属于跳过型尾部，只计数不解析。
    let body = &data[24..24 + need];
    let skipped = (payload_len - need) as u64;

    let mask: u64 = (1u64 << width) - 1; // width ∈ 1..=32，移位合法
    let w = width as u32;

    let mut acc: u64 = 0;
    let mut nbits: u32 = 0;
    let mut seen: u64 = 0;
    let mut minv: u64 = u64::MAX;
    let mut maxv: u64 = 0;
    let mut sum: u64 = 0; // 上界 < 2^52，累加不会溢出

    // 逐字节喂入位流；每个字节后尽量按 width 切值，恰好切出 count 个为止。
    for &byte in body {
        acc |= (byte as u64) << nbits;
        nbits += 8;
        while nbits >= w {
            let v = acc & mask;
            acc >>= width;
            nbits -= w;

            sum += v;
            if v < minv {
                minv = v;
            }
            if v > maxv {
                maxv = v;
            }
            seen += 1;
            if seen == count as u64 {
                break; // 末字节中的尾位（含最后一字节的填充位）自然被丢弃
            }
        }
        if seen == count as u64 {
            break;
        }
    }

    // 契约：取值个数为 0 时 min/max/total 均为 0。
    let (min_out, max_out) = if count == 0 {
        (0u64, 0u64)
    } else {
        (minv, maxv)
    };
    let total = (sum as f64) * scale;

    Ok(Report {
        values: count as u64,
        min: min_out,
        max: max_out,
        skipped,
        total,
    })
}
