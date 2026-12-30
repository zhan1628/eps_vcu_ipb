"""Continuous EPS tracking report. Positive error = actual minus requested angle."""

from pathlib import Path
import json
import can
import numpy as np
import pandas as pd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

STEP = 0.02
MAX_GAP = 0.06


def align_stream(rows, grid):
    """Interpolate only between valid neighbouring samples, never across gaps."""
    a = np.asarray(rows, dtype=float)
    if len(a) < 2:
        raise ValueError("Insufficient angle samples")
    if np.any(np.diff(a[:, 0]) <= 0):
        raise ValueError("Duplicate or backwards timestamps in angle stream")
    right = np.searchsorted(a[:, 0], grid, side="right").clip(1, len(a) - 1)
    left = right - 1
    valid = (
        (grid >= a[0, 0])
        & (grid <= a[-1, 0])
        & (a[right, 0] - a[left, 0] <= MAX_GAP)
        & (a[left, 2] == 1)
        & (a[right, 2] == 1)
    )
    values = np.interp(grid, a[:, 0], a[:, 1])
    valid &= np.isfinite(values)
    values[~valid] = np.nan
    return values


def segments(t, target, actual):
    valid = np.isfinite(target) & np.isfinite(actual)
    slope = np.r_[np.nan, np.diff(target) / STEP]
    labels = np.where(
        slope > 5, "increasing", np.where(slope < -5, "decreasing", "hold")
    ).astype(object)
    labels[~valid | ~np.isfinite(slope)] = "invalid"
    # Short runs are labelled transient, not silently assigned to a manoeuvre.
    bounds = np.r_[0, np.flatnonzero(labels[1:] != labels[:-1]) + 1, len(t)]
    for a, b in zip(bounds[:-1], bounds[1:]):
        if labels[a] != "invalid" and (b - a) * STEP < 0.2:
            labels[a:b] = "transient"
    bounds = np.r_[0, np.flatnonzero(labels[1:] != labels[:-1]) + 1, len(t)]
    result = []
    for a, b in zip(bounds[:-1], bounds[1:]):
        e = actual[a:b] - target[a:b]
        finite = e[np.isfinite(e)]
        result.append(
            {
                "start_s": t[a],
                "end_s": t[b - 1],
                "sample_duration_s": (b - a) * STEP,
                "type": labels[a],
                "MAE_deg": float(np.mean(abs(finite))) if len(finite) else None,
                "max_abs_error_deg": float(max(abs(finite))) if len(finite) else None,
            }
        )
    return labels, result


def estimate_delay(target, actual):
    """Local derivative correlation; report unavailable for uninformative ramps."""
    x = np.diff(target) / STEP
    y = np.diff(actual) / STEP
    if len(x) < 100 or not np.all(np.isfinite(x)) or not np.all(np.isfinite(y)):
        return None, "insufficient_contiguous_data"
    if np.std(x) < 10 or np.std(y) < 10:
        return None, "insufficient_speed_variation"
    # Use identical target support at every candidate lag (0..500 ms).
    base = x[:-25]
    scores = []
    for k in range(26):
        q = y[k : k + len(base)]
        scores.append(float(np.corrcoef(base, q)[0, 1]) if np.std(q) > 1e-8 else -1)
    best = int(np.argmax(scores))
    if best == 25 or scores[best] < 0.8:
        return None, "weak_correlation_or_search_boundary"
    distant = [s for k, s in enumerate(scores) if abs(k - best) >= 3]
    if scores[best] - max(distant) < 0.02:
        return None, "ambiguous_peak"
    return best * 20, "estimated_20ms_resolution"


def analyze_log(path, db, output, channel=1):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    streams = {0x174: [], 0x270: []}
    speed = []
    decode_errors = 0
    with can.BLFReader(path) as reader:
        reader.start_timestamp = 0
        for f in reader:
            if f.channel + 1 != channel or f.arbitration_id not in (
                0x174,
                0x270,
                0x221,
            ):
                continue
            try:
                d = db.get_message_by_frame_id(f.arbitration_id).decode(
                    f.data, decode_choices=False
                )
            except Exception:
                decode_errors += 1
                if f.arbitration_id in streams:
                    streams[f.arbitration_id].append((f.timestamp, np.nan, 0))
                continue
            if f.arbitration_id == 0x174:
                valid = d["SAS_SASStsSnsr"] == 1 and d["SAS_SASStsCal"] == 1
                streams[0x174].append(
                    (f.timestamp, d["SAS_SteerWheelAngle"], int(valid))
                )
            elif f.arbitration_id == 0x270:
                streams[0x270].append(
                    (
                        f.timestamp,
                        d["PAM_TrgtEPSStrgWhlAng"],
                        int(d["PAM_CmdEPSSts"] == 2),
                    )
                )
            else:
                speed.append(
                    (
                        f.timestamp,
                        d["ABS_VehSpdLgt"],
                        int(d["ABS_VehSpdLgtStatus"] == 0),
                    )
                )
    if any(len(v) < 2 for v in streams.values()):
        raise ValueError("Missing target/actual angle on selected channel")
    start = max(v[0][0] for v in streams.values())
    end = min(v[-1][0] for v in streams.values())
    t = np.arange(start, end, STEP)
    target = align_stream(streams[0x270], t)
    actual = align_stream(streams[0x174], t)
    valid = np.isfinite(target) & np.isfinite(actual)
    if not valid.any():
        raise ValueError(
            "No overlapping valid target and calibrated actual angle samples"
        )
    error = actual - target
    ev = error[valid]
    tv = t[valid]
    labels, parts = segments(t, target, actual)
    delays = []
    for i in range(0, max(0, len(t) - 149), 50):
        delay, status = estimate_delay(target[i : i + 150], actual[i : i + 150])
        delays.append(
            {"start_s": t[i], "end_s": t[i + 149], "delay_ms": delay, "status": status}
        )
    stats = {
        "file": path.name,
        "channel": channel,
        "overlap_s": end - start,
        "valid_samples": int(sum(valid)),
        "excluded_samples": int(sum(~valid)),
        "valid_sample_fraction": float(np.mean(valid)),
        "MAE_deg": float(np.mean(abs(ev))),
        "RMSE_deg": float(np.sqrt(np.mean(ev**2))),
        "P95_abs_error_deg": float(np.percentile(abs(ev), 95)),
        "max_abs_error_deg": float(max(abs(ev))),
        "max_error_time_s": float(tv[np.argmax(abs(ev))]),
        "signed_mean_error_deg": float(np.mean(ev)),
        "decode_errors": decode_errors,
    }
    stem = path.name
    pd.DataFrame(
        {
            "time_s": t,
            "target_deg": target,
            "actual_deg": actual,
            "error_deg": error,
            "valid": valid,
            "segment": labels,
        }
    ).to_csv(output / (stem + ".tracking.csv"), index=False, encoding="utf-8-sig")
    pd.DataFrame(parts).to_csv(
        output / (stem + ".segments.csv"), index=False, encoding="utf-8-sig"
    )
    pd.DataFrame(delays, columns=["start_s", "end_s", "delay_ms", "status"]).to_csv(
        output / (stem + ".delay.csv"), index=False, encoding="utf-8-sig"
    )
    fig, axes = plt.subplots(3, 1, figsize=(13, 9), sharex=True)
    axes[0].plot(t, target, label="Target")
    axes[0].plot(t, actual, label="Actual", alpha=0.8)
    axes[0].set_ylabel("Angle (deg)")
    axes[0].legend()
    axes[1].plot(t, error, color="tab:red")
    axes[1].axhline(0, color="gray", lw=0.7)
    axes[1].set_ylabel("Actual - target (deg)")
    if len(speed) > 1:
        sv = align_stream(speed, t)
        axes[2].plot(t, sv, label="Vehicle speed")
        axes[2].legend()
    else:
        axes[2].text(
            0.05, 0.5, "Vehicle speed unavailable", transform=axes[2].transAxes
        )
    axes[2].set_ylabel("Speed (km/h)")
    axes[2].set_xlabel("BLF relative time (s)")
    for ax in axes:
        ax.grid(alpha=0.25)
    fig.suptitle(stem + "\nContinuous tracking (invalid samples excluded)")
    fig.tight_layout()
    fig.savefig(output / (stem + ".tracking.png"), dpi=140)
    plt.close(fig)
    return stats


def run_batch(files, db, output, channel=1, progress=None):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    rows = []
    failures = []
    for index, path in enumerate(files, 1):
        if progress:
            progress(index, len(files), path.name)
        print("Continuous:", path.name, flush=True)
        try:
            rows.append(analyze_log(path, db, output, channel))
        except Exception as exc:
            failures.append({"file": path.name, "error": str(exc)})
    pd.DataFrame(rows).to_csv(output / "summary.csv", index=False, encoding="utf-8-sig")
    (output / "failures.json").write_text(
        json.dumps(failures, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (output / "说明.txt").write_text(
        "连续跟随分析：时间为BLF相对时间；误差=实际角-目标角。\n默认通道1；20ms公共采样网格；最多插值跨越60ms。实际角要求传感器有效且已标定，目标要求EPS控制状态为2。无效点和缺口不参与指标。\n动作分段：目标角速度超过±5deg/s判为增大/减小，否则保持；不足0.2秒标为transient，invalid为无效。分段阈值是初始分析参数，不是验收标准。\n延迟：3秒窗口、1秒步进，角速度相关法搜索0至500ms；输出分辨率20ms。低变化、弱相关、峰值不明确或达到搜索上界时不提供数值。它是估计值，不是控制器内部延迟。\nsummary.csv为有效采样点统计，不进行延迟补偿，不输出合格判定、综合分或未经标定的雷达图。\n目前验证样本均为静止转向；不自动判定整车泊车阶段。\n",
        encoding="utf-8",
    )
    if failures:
        print("Continuous report failures:", failures)
    return failures
