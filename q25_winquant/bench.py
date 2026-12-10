
import time

import cases
import core


def main():
    for case in ("full", "sparse", "single", "mixed", "replay", "numeric"):
        ev = cases.events(case, 11)
        core.reset_stats()
        t0 = time.perf_counter()
        got = core.quantiles(iter(ev))
        dt = (time.perf_counter() - t0) * 1e3
        st = core.stats()
        print("case=%s events=%d windows=%d skipped=%d alloc=%d ms=%.3f total=%.17g q90=%.17g"
              % (case, len(ev), got["windows"], got["skipped"], st["alloc"], dt,
                 got["total"], got["q90_sum"]))
    ev = cases.events("bulk", 12)
    best = 0.0
    for _ in range(3):
        t0 = time.perf_counter()
        core.quantiles(iter(ev))
        dt = time.perf_counter() - t0
        rate = len(ev) / dt if dt > 0 else 0.0
        if rate > best:
            best = rate
    print("bulk events=%d events_per_s=%.0f" % (len(ev), best))
    print("done")


if __name__ == "__main__":
    main()
