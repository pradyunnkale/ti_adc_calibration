"""Design all differentiators, verify them on an independent grid, plot them."""
from common import *
from fir_design import METHOD_LABELS, METHODS, characterise_fir, fir_response


def main(cfg, out):
    band = cfg["spec"]["band_hz"]
    bank = filter_bank(cfg)
    rows, resp = [], []
    f = np.linspace(0, FS / 2, 801)
    w = 2 * np.pi * f / FS
    for name, c in bank.items():
        method, taps = name.split("-")
        rows.append({"method": method, "taps": int(taps),
                     **characterise_fir(c, FS, band, cfg["fir"]["verify_points"]),
                     **{f"c{k}": v for k, v in enumerate(c, 1)}})
        h = fir_response(c, w)
        rel = np.r_[2 * np.dot(np.arange(1, len(c) + 1), c) - 1, h[1:] / w[1:] - 1]
        resp += [{"method": method, "taps": int(taps), "freq_mhz": a / 1e6, "response": b,
                  "ideal": d, "error": b - d, "relative_error": r}
                 for a, b, d, r in zip(f, h, w, rel)]
    write_csv(out / "fir_metrics.csv", rows)
    write_csv(out / "fir_response.csv", resp)

    shown = [5, 7, 9, 11]
    fig, axes = plt.subplots(1, 4, figsize=(15, 4), sharey=True)
    for ax, t in zip(axes, shown):
        ax.plot(f / 1e6, w, color=INK, lw=1.2, ls="--", label="Ideal H = w")
        for m in METHODS:
            ax.plot(f / 1e6, fir_response(bank[f"{m}-{t}"], w), color=METHOD_COLORS[m],
                    label=METHOD_LABELS[m])
        ax.axvline(band / 1e6, color=MUTED, ls=":", lw=1.1, label="150 MHz band edge")
        ax.set(title=f"{t} taps", xlabel="Frequency (MHz)", xlim=(0, 200))
    axes[0].set_ylabel("Slope response H (rad/sample)")
    fig.legend(*axes[0].get_legend_handles_labels(), loc="lower center", ncol=7,
               bbox_to_anchor=(0.5, -0.09))
    save_figure(fig, out, "fir_response")

    fig, axes = plt.subplots(2, 4, figsize=(15, 7), sharex=True, sharey="row")
    inside = f <= band
    for col, t in enumerate(shown):
        for m in METHODS:
            e = (fir_response(bank[f"{m}-{t}"], w) - w)[inside]
            axes[0, col].plot(f[inside] / 1e6, e, color=METHOD_COLORS[m], label=METHOD_LABELS[m])
            axes[1, col].semilogy(f[inside] / 1e6, np.maximum(np.abs(e), 1e-6),
                                  color=METHOD_COLORS[m])
        axes[0, col].set(title=f"{t} taps", ylim=(-0.5, 0.5))
        axes[1, col].set(xlabel="Frequency (MHz)", ylim=(1e-4, 3))
    axes[0, 0].set_ylabel("Signed error H - w (rad/sample)")
    axes[1, 0].set_ylabel("|H - w| (rad/sample)")
    fig.legend(*axes[0, 0].get_legend_handles_labels(), loc="lower center", ncol=5,
               bbox_to_anchor=(0.5, 0.0))
    save_figure(fig, out, "fir_error")

    for r in rows:
        print(f"{r['method']:9s}{r['taps']:3d}  max|e| {r['max_abs_error']:.4f} at "
              f"{r['freq_max_error_mhz']:6.1f} MHz  rms {r['rms_error']:.4f}  "
              f"slope {r['dc_slope']:.4f}  L1 {r['l1_norm']:.3f}")


if __name__ == "__main__":
    run_script(main, __doc__)
