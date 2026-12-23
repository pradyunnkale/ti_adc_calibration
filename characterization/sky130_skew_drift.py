"""How far skew moves after a one-time calibration at 27 C and 1.80 V.

The same seed gives the same devices, so each copy is one physical path seen at
several conditions. Any four consecutive copies form one ADC; a shift common to
its four channels is removed because it makes no spur.
"""
from concurrent.futures import ProcessPoolExecutor

from common import *
from sky130_skew import PATHS, find_pdk, simulate

CONDITIONS = {"27 C, 1.80 V": (1.8, 27), "85 C, 1.80 V": (1.8, 85), "27 C, 1.71 V": (1.71, 27)}
NAMES = ["1 large buffer", "3-stage buffer chain", "flip-flop + 2 buffers"]


def main(cfg, out):
    pdk = find_pdk()
    seeds = [1] if cfg["quick_mode"] else [1, 2]
    with ProcessPoolExecutor(max_workers=14) as pool:
        jobs = {(p, c, s): pool.submit(simulate, pdk, PATHS[p], "tt", *CONDITIONS[c], s, 24)
                for p in NAMES for c in CONDITIONS for s in seeds}
        res = {k: f.result()[0] for k, f in jobs.items()}
    rows, w = [], 2 * np.pi * cfg["spec"]["band_hz"]
    for p in NAMES:
        skew = {}
        for c in CONDITIONS:
            d = np.concatenate([res[p, c, s] for s in seeds]).reshape(-1, 4)
            skew[c] = d - d.mean(-1, keepdims=True)
        base = skew["27 C, 1.80 V"]
        for c in list(CONDITIONS)[1:]:
            drift = skew[c] - base
            image = np.abs(np.fft.fft(drift, axis=-1))[:, 1:].max(-1) / 4 * w    # residual spur, 150 MHz
            rows.append({"path": p, "condition": c, "adcs": len(drift),
                         "skew_rms_ps": np.sqrt(np.mean(base ** 2) * 4 / 3) * 1e12,
                         "drift_rms_ps": np.sqrt(np.mean(drift ** 2) * 4 / 3) * 1e12,
                         "median_drift_only_sfdr": -20 * np.log10(np.median(image)),
                         "worst_drift_only_sfdr": -20 * np.log10(image.max())})
            r = rows[-1]
            print(f"{p:24s}{c:14s} skew {r['skew_rms_ps']:.2f} ps  drift {r['drift_rms_ps']:.2f} ps  "
                  f"SFDR limit at 150 MHz: median {r['median_drift_only_sfdr']:.1f}, worst of {len(drift)} {r['worst_drift_only_sfdr']:.1f} dBc")
    write_csv(out / "sky130_skew_drift.csv", rows)


if __name__ == "__main__":
    run_script(main, __doc__)
