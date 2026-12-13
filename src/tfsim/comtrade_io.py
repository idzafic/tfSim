import argparse
import os
import numpy as np
import matplotlib.pyplot as plt


def read_comtrade(base_or_cfg_path: str) -> dict:
    """Reads an IEEE C37.111 COMTRADE (.cfg + .dat) pair (ASCII, BINARY, BINARY32 or FLOAT32) and reconstructs

    scaled physical values (y = a * count + b) and time in milliseconds.
    """
    if base_or_cfg_path.lower().endswith(".cfg") or base_or_cfg_path.lower().endswith(".dat"):
        base_path = os.path.splitext(base_or_cfg_path)[0]
    else:
        base_path = base_or_cfg_path

    cfg_path = f"{base_path}.cfg"
    dat_path = f"{base_path}.dat"

    if not os.path.exists(cfg_path) or not os.path.exists(dat_path):
        raise FileNotFoundError(f"Could not find both {cfg_path} and {dat_path}")

    with open(cfg_path, "r", encoding="ascii") as f:
        lines = [line.strip() for line in f if line.strip()]

    header_parts = lines[0].split(",")
    station_name = header_parts[0]
    rec_dev_id = header_parts[1] if len(header_parts) > 1 else ""
    rev_year = header_parts[2] if len(header_parts) > 2 else "1991"

    counts_parts = lines[1].split(",")
    total_ch = int(counts_parts[0])
    n_analog = int(counts_parts[1].rstrip("A"))
    n_digital = int(counts_parts[2].rstrip("D"))

    channels = []
    for idx in range(n_analog):
        parts = lines[2 + idx].split(",")
        channels.append(
            {
                "index": int(parts[0]),
                "name": parts[1],
                "phase": parts[2],
                "unit": parts[4],
                "a": float(parts[5]),
                "b": float(parts[6]),
                "skew": float(parts[7]),
                "min": int(parts[8]),
                "max": int(parts[9]),
                "primary": float(parts[10]),
                "secondary": float(parts[11]),
                "ps": parts[12] if len(parts) > 12 else "P",
            }
        )

    cursor = 2 + n_analog + n_digital
    freq_hz = float(lines[cursor])
    n_rates = int(lines[cursor + 1])
    rate_info = lines[cursor + 2].split(",")
    fs_hz = float(rate_info[0])
    n_samples = int(rate_info[1])
    trigger_time_str = lines[cursor + 2 + n_rates + 1]
    file_type = lines[cursor + 2 + n_rates + 2].upper()
    time_mult = float(lines[cursor + 2 + n_rates + 3])

    if file_type == "ASCII":
        raw_data = np.loadtxt(dat_path, delimiter=",")
        if raw_data.ndim == 1:
            raw_data = raw_data[None, :]
        t_raw = raw_data[:, 1]
        analog_counts = raw_data[:, 2 : 2 + n_analog].T
    elif file_type in ("BINARY", "BINARY32", "FLOAT32"):
        # sample number (u4), time stamp (u4), analog values (i2, i4 or f4), digital words (u2 per 16 channels)
        a_type = {"BINARY": "<i2", "BINARY32": "<i4", "FLOAT32": "<f4"}[file_type]
        n_dig_words = (n_digital + 15) // 16
        fields = [("n", "<u4"), ("t", "<u4"), ("a", a_type, (n_analog,))]
        if n_dig_words > 0:
            fields.append(("d", "<u2", (n_dig_words,)))
        rec_dtype = np.dtype(fields)
        rec = np.fromfile(dat_path, dtype=rec_dtype)
        t_raw = rec["t"].astype(np.float64)
        analog_counts = rec["a"].T.astype(np.float64)
    else:
        raise NotImplementedError(f"Unsupported COMTRADE data format {file_type}.")

    timestamps_us = t_raw * time_mult
    time_ms = timestamps_us * 1e-3

    analog_scaled = np.zeros_like(analog_counts, dtype=np.float64)
    for ch_idx, ch in enumerate(channels):
        analog_scaled[ch_idx] = ch["a"] * analog_counts[ch_idx] + ch["b"]

    return {
        "station_name": station_name,
        "rec_dev_id": rec_dev_id,
        "rev_year": rev_year,
        "freq_hz": freq_hz,
        "fs_hz": fs_hz,
        "n_samples": n_samples,
        "trigger_time": trigger_time_str,
        "time_ms": time_ms,
        "channels": channels,
        "data": analog_scaled,
    }


def plot_comtrade(record: dict, trigger_ms: float = 20.0, save_png: str = None):
    """Plots all Voltage and Current channels from a parsed COMTRADE record."""
    time_ms = record["time_ms"]
    channels = record["channels"]
    data = record["data"]

    v_indices = [i for i, ch in enumerate(channels) if ch["unit"].upper().startswith("V")]
    i_indices = [i for i, ch in enumerate(channels) if ch["unit"].upper().startswith("A")]

    # Check if this is a combined dual-terminal file (12 channels) or single-terminal (6 channels)
    is_dual = len(v_indices) == 6 and len(i_indices) == 6

    if is_dual:
        fig, axes = plt.subplots(2, 2, figsize=(14, 8), sharex=True)
        groups = [
            (axes[0, 0], v_indices[:3], "Left Terminal Voltages", "Voltage (kV)", 1e-3),
            (axes[1, 0], i_indices[:3], "Left Terminal Currents", "Current (kA)", 1e-3),
            (axes[0, 1], v_indices[3:], "Right Terminal Voltages", "Voltage (kV)", 1e-3),
            (axes[1, 1], i_indices[3:], "Right Terminal Currents", "Current (kA)", 1e-3),
        ]
    else:
        fig, axes = plt.subplots(2, 1, figsize=(12, 7), sharex=True)
        groups = [
            (axes[0], v_indices, f"{record['station_name']} — Phase Voltages", "Voltage (kV)", 1e-3),
            (axes[1], i_indices, f"{record['station_name']} — Phase Currents", "Current (kA)", 1e-3),
        ]

    colors = {"A": "#d62728", "B": "#2ca02c", "C": "#1f77b4"}

    for ax, idxs, title, ylabel, scale in groups:
        for idx in idxs:
            ch = channels[idx]
            c = colors.get(ch["phase"].upper(), None)
            ax.plot(time_ms, data[idx] * scale, label=f"{ch['name']} ({ch['phase']})", color=c, linewidth=1.3)
        ax.axvline(trigger_ms, color="k", linestyle="--", linewidth=1.0, label="Fault Inception")
        ax.set_title(title, fontsize=11, fontweight="bold")
        ax.set_ylabel(ylabel)
        ax.grid(True, linestyle=":", alpha=0.6)
        ax.legend(loc="upper right", fontsize=9)

    for ax in np.atleast_1d(axes)[-1:]:
        if isinstance(ax, np.ndarray):
            for sub_ax in ax:
                sub_ax.set_xlabel("Time (ms)")
        else:
            ax.set_xlabel("Time (ms)")

    fig.suptitle(
        f"COMTRADE Record: {record['station_name']} ({record['rec_dev_id']}) | Fs = {record['fs_hz']:.0f} Hz",
        fontsize=13,
        fontweight="bold",
    )
    plt.tight_layout()

    if save_png:
        plt.savefig(save_png, dpi=150)
        print(f"[Saved Plot] {save_png}")
    else:
        plt.show()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Read and Plot IEEE C37.111 COMTRADE Files")
    parser.add_argument("comtrade_file", type=str, help="Path to .cfg, .dat, or base filename")
    parser.add_argument("--trigger-ms", type=float, default=20.0, help="Fault inception marker in ms (default: 20.0)")
    parser.add_argument("--save-png", type=str, default=None, help="Optional output PNG path instead of interactive window")
    args = parser.parse_args()

    rec = read_comtrade(args.comtrade_file)
    print(f"Loaded {rec['station_name']} ({rec['rec_dev_id']}): {rec['n_samples']} samples @ {rec['fs_hz']:.0f} Hz")
    plot_comtrade(rec, trigger_ms=args.trigger_ms, save_png=args.save_png)
