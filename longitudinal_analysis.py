"""VCU/IPB preview: diagnostic statistics, NOT an acceptance-test implementation."""

from pathlib import Path
import html
import json
import hashlib
import can
import numpy as np
import pandas as pd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

STEP = 0.02
MAX_AGE = 0.06
SIGNALS = {
    0x270: [
        "APA_Torque_Request",
        "APA_Torque_Request_Status",
        "APA_Decelerate_Request",
        "APA_Decelerate_Request_Status",
        "APA_FunctionModeSts",
        "APA_Standstill_Req",
        "PAM_ESP_Target_Gear_Request",
        "APA_IPB_ParkingModeSts",
        "APA_EPBRequest",
        "PAM_FailureBrakeMode",
    ],
    0x111: [
        "VCU_IndicatedRealEngTorqWhl",
        "VCU_IndicatedEngError",
        "VCU_Request_Response",
        "VCU_Available",
        "VCU_IndicatedDriverOverride",
    ],
    0x123: ["VCU_GearSelectorReq", "VCU_DriverIntervention"],
    0x188: [
        "HTCU_APA_WorkSts",
        "HTCU_APAFailure",
        "VCU_CoastRegTrqFA",
        "VCU_CoastRegTrqRA",
        "VCU_CoastRegTrqFA_STS",
        "VCU_CoastRegTrqRA_STS",
    ],
    0x212: [
        "ESP_vxwWheelRawRL",
        "ESP_vxwWheelRawRR",
        "ESP_vxwWheelRLValid",
        "ESP_vxwWheelRRValid",
    ],
    0x171: ["IPB_PlungerPressure", "IPB_PlungerPressure_Status"],
    0x223: [
        "IPB_ParkingWorkSts",
        "IPB_APAavailability",
        "IPB_RPAavailability",
        "IPB_PAMFailureSts",
    ],
    0x242: ["ESP_Algt", "ESP_AlgtStatus"],
}


def sample_hold(rows, grid):
    if not rows:
        return np.full(len(grid), np.nan)
    a = np.asarray(rows, float)
    if np.any(np.diff(a[:, 0]) <= 0):
        raise ValueError(
            "Duplicate/backwards timestamps; stream cannot be aligned safely"
        )
    ix = np.searchsorted(a[:, 0], grid, side="right") - 1
    values = a[np.maximum(ix, 0), 1].copy()
    values[(ix < 0) | (grid - a[np.maximum(ix, 0), 0] > MAX_AGE)] = np.nan
    return values


def load_signals(path, db, channel):
    streams = {s: [] for names in SIGNALS.values() for s in names}
    counts = {}
    errors = {}
    missing = []
    messages = {}
    signal_map = {mid: list(names) for mid, names in SIGNALS.items()}
    for name in [
        "ESP_VehicleStandstill",
        "ESP_EPBStatus",
        "EPB_DriverInt",
        "ESP_BrakePedalStatus",
    ]:
        streams[name] = []
        found = False
        for message in db.messages:
            if name in {sig.name for sig in message.signals}:
                signal_map.setdefault(message.frame_id, []).append(name)
                found = True
                break
        if not found:
            missing.append(name)
    for mid, names in signal_map.items():
        try:
            messages[mid] = db.get_message_by_frame_id(mid)
        except KeyError:
            missing.extend(names)
            continue
        existing = {s.name for s in messages[mid].signals}
        missing.extend(s for s in names if s not in existing)
    with can.BLFReader(path) as reader:
        reader.start_timestamp = 0
        for frame in reader:
            mid = frame.arbitration_id
            if mid not in messages or frame.channel + 1 != channel:
                continue
            counts[hex(mid)] = counts.get(hex(mid), 0) + 1
            message = messages[mid]
            try:
                values = message.decode(frame.data, decode_choices=False)
                raw = message.decode(frame.data, decode_choices=False, scaling=False)
                for s in message.signals:
                    if s.name not in streams:
                        continue
                    v = values[s.name]
                    if (
                        (s.raw_invalid is not None and raw[s.name] == s.raw_invalid)
                        or (s.minimum is not None and v < s.minimum)
                        or (s.maximum is not None and v > s.maximum)
                    ):
                        v = np.nan
                    streams[s.name].append((frame.timestamp, v))
            except Exception as exc:
                errors[hex(mid)] = errors.get(hex(mid), 0) + 1
                for name in signal_map[mid]:
                    streams[name].append((frame.timestamp, np.nan))
    req = streams["APA_FunctionModeSts"]
    if len(req) < 2:
        raise ValueError("Missing 0x270 request timeline on selected channel")
    grid = np.arange(req[0][0], req[-1][0] + STEP / 2, STEP)
    if len(grid) < 2:
        raise ValueError("Recording is too short")
    aligned = {s: sample_hold(rows, grid) for s, rows in streams.items()}
    return (
        grid,
        aligned,
        {
            "frames": counts,
            "decode_errors": errors,
            "missing_dbc_signals": missing,
            "absent_log_signals": [s for s, r in streams.items() if not r],
        },
    )


def wheel_acceleration(speed):
    """Trailing 100 ms least-squares speed slope, with no crossing of gaps."""
    out = np.full(len(speed), np.nan)
    x = np.arange(6) * STEP
    x -= x.mean()
    for i in range(5, len(speed)):
        y = speed[i - 5 : i + 1] / 3.6
        if np.all(np.isfinite(y)):
            out[i] = np.dot(x, y - y.mean()) / np.dot(x, x)
    return out


def describe(t, request, actual, eligible):
    mask = eligible & np.isfinite(request) & np.isfinite(actual)
    out = {
        "eligible_samples": int(sum(eligible)),
        "valid_samples": int(sum(mask)),
        "valid_duration_s": float(sum(mask) * STEP),
        "status": "有有效区间，仅供诊断" if mask.any() else "无有效测试区间",
    }
    if mask.any():
        e = actual[mask] - request[mask]
        out.update(
            MAE=float(np.mean(abs(e))),
            RMSE=float(np.sqrt(np.mean(e * e))),
            P95_abs_error=float(np.percentile(abs(e), 95)),
            max_abs_error=float(max(abs(e))),
            max_error_time_s=float(t[mask][np.argmax(abs(e))]),
        )
    return out, mask


def event_rows(t, mask, request, actual):
    edges = np.diff(np.r_[False, mask, False].astype(int))
    result = []
    for a, b in zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)):
        e = actual[a:b] - request[a:b]
        result.append(
            {
                "start_s": t[a],
                "last_sample_s": t[b - 1],
                "duration_s": (b - a) * STEP,
                "samples": b - a,
                "MAE": float(np.mean(abs(e))),
                "max_abs_error": float(max(abs(e))),
            }
        )
    return result


def analyze_arrays(t, s):
    req = s["APA_Torque_Request"]
    act = s["VCU_IndicatedRealEngTorqWhl"]
    vcu_on = (
        (s["APA_Torque_Request_Status"] == 1)
        & (s["APA_FunctionModeSts"] == 2)
        & (s["HTCU_APA_WorkSts"] == 2)
        & (s["HTCU_APAFailure"] == 0)
        & (s["VCU_IndicatedEngError"] == 0)
        & (s["VCU_DriverIntervention"] == 0)
    )
    vcu, vm = describe(t, req, act, vcu_on)
    wheel = (s["ESP_vxwWheelRawRL"] + s["ESP_vxwWheelRawRR"]) / 2
    wheel[(s["ESP_vxwWheelRLValid"] != 0) | (s["ESP_vxwWheelRRValid"] != 0)] = np.nan
    acc = wheel_acceleration(wheel)
    # Derivative of speed magnitude: braking is negative in either travel direction.
    ipb_on = (
        (s["APA_Decelerate_Request_Status"] == 1)
        & (s["APA_FunctionModeSts"] == 2)
        & np.isin(s["IPB_ParkingWorkSts"], [2, 3])
        & (s["APA_Decelerate_Request"] < 0)
        & (wheel >= 1)
    )
    ipb, im = describe(t, s["APA_Decelerate_Request"], acc, ipb_on)
    pressure = s["IPB_PlungerPressure"].copy()
    pressure[s["IPB_PlungerPressure_Status"] != 0] = np.nan
    body = s["ESP_Algt"].copy()
    body[s["ESP_AlgtStatus"] != 0] = np.nan
    return {"VCU": vcu, "IPB": ipb}, vm, im, wheel, acc, pressure, body


def render_plot(path, t, s, stats, vm, im, wheel, acc, pressure, body, out):
    fig, ax = plt.subplots(5, 1, figsize=(14, 14), sharex=True)
    tr = s["APA_Torque_Request"].copy()
    tr[s["APA_Torque_Request_Status"] != 1] = np.nan
    dr = s["APA_Decelerate_Request"].copy()
    dr[s["APA_Decelerate_Request_Status"] != 1] = np.nan
    ax[0].plot(t, tr, label="Requested torque (request flag on)")
    ax[0].plot(t, s["VCU_IndicatedRealEngTorqWhl"], label="Reported wheel torque")
    ax[0].set_ylabel("Torque (Nm)")
    ax[1].plot(t, dr, label="Requested deceleration (request flag on)")
    ax[1].plot(t, acc, label="Rear-wheel speed slope (100 ms)")
    ax[1].plot(t, body, alpha=0.5, label="Body acceleration (reference only)")
    ax[1].set_ylabel("Acceleration (m/s2)")
    ax[2].plot(t, pressure, label="Plunger pressure (valid)")
    ax[2].set_ylabel("Pressure (bar)")
    ax[3].plot(t, wheel, label="Mean rear-wheel speed (valid)")
    ax[3].set_ylabel("Speed (km/h)")
    ax[4].step(t, vm.astype(int), where="post", label="VCU evaluated")
    ax[4].step(t, im.astype(int), where="post", label="IPB evaluated")
    ax[4].set_ylabel("Evaluation mask")
    ax[4].set_ylim(-0.1, 1.2)
    for a in ax:
        a.legend(loc="upper right", fontsize=8)
        a.grid(alpha=0.2)
    ax[-1].set_xlabel("BLF relative time (s)")
    suffix = (
        "NO VALID TEST INTERVALS"
        if not (vm.any() or im.any())
        else "DIAGNOSTIC ONLY - NO PASS/FAIL"
    )
    keep = ([0] if "VCU" in stats else []) + ([1,2] if "IPB" in stats else []) + [3,4]
    from matplotlib.gridspec import GridSpec
    grid = GridSpec(len(keep),1,figure=fig)
    for i,axis in enumerate(ax):
        if i not in keep:fig.delaxes(axis)
        else:axis.set_subplotspec(grid[keep.index(i)])
    ax[4].clear()
    for mask,key in [(vm,"VCU"),(im,"IPB")]:
        if key in stats:ax[4].step(t,mask.astype(int),where="post",label=key+" evaluated")
    ax[4].legend();ax[4].set_ylabel("Evaluation mask");ax[4].set_xlabel("BLF relative time (s)")
    fig.suptitle(path.name + "\n" + suffix)
    fig.tight_layout()
    fig.savefig(out, dpi=110)
    plt.close(fig)


NOTES = """这是VCU/IPB规则分析版，自动计算结果仍需实车方法验证。请求无效时不画请求物理值，避免将填充值误认为真实命令。
使用用户提供的DBC；程序不保证DBC与日志版本匹配。按通道分开解码，零阶保持对齐到20ms网格，报文超过60ms不再沿用。缺失状态、解码失败、超出DBC范围均不视为有效。
VCU统计要求请求有效、APA Active、HTCU Active、无HTCU故障、无发动机错误和无档位干预。统计包括动态跟随过程，不等同于稳态误差；暂未处理靠齿力例外、换档全过程和完整驾驶员干预逻辑，因此不输出规范合格判定。
IPB统计要求请求有效、APA Active、IPB处于APA或RPA激活、请求为负且有效后轮平均速度≥1km/h。按原始后轮平均轮速做100ms后向线性拟合求导；前进/后退减速均为负。该滤波具有滞后，不用于测量规范响应延迟。低于1km/h、停车保压区间不参与误差统计。
车身纵向加速度仅辅助展示，未做坡度/方向修正。压力只展示其有效数据，不冒充已识别建压时刻。无效或缺少数据标为不可评估，不算通过。新增performance.csv计算可识别平台/斜阶跃动作的延迟、超调、稳态误差、调整时间和变化率。IPB时限采用用户确认的Ts<600ms、Td1<150ms、Td<300ms。IPB计时受轮速拟合/压力阈值影响，仅作估算。rules.csv逐项显示已观测、未覆盖、缺少信号、待配置，不产生整车通过结论。综合分和雷达图未启用。
"""


def run_longitudinal(
    files, db, output, channel=1, dbc_path=None, rules_path=None, progress=None, subsystems=("VCU", "IPB")
):
    from performance_rules import load_config, write_extended

    config = load_config(rules_path)
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    summaries = []
    failures = []
    cards = []
    for index, path in enumerate(files, 1):
        if progress:
            progress(index, len(files), path.name)
        print("VCU/IPB analysis:", path.name, flush=True)
        try:
            t, s, quality = load_signals(path, db, channel)
            stats, vm, im, wheel, acc, pressure, body = analyze_arrays(t, s)
            perf, checks = write_extended(
                output, path.name, t, s, vm, im, wheel, acc, pressure, config, subsystems=subsystems
            )
            stats = {k:v for k,v in stats.items() if k in subsystems}
            for subsystem in stats:
                row = {"file": path.name, "subsystem": subsystem, **stats[subsystem]}
                summaries.append(row)
            series = {
                "time_s": t,
                **s,
                "rear_speed_kph": wheel,
                "estimated_accel_m_s2": acc,
                "VCU_evaluated": vm,
                "IPB_evaluated": im,
            }
            pd.DataFrame(series).to_csv(
                output / (path.name + ".signals.csv"), index=False, encoding="utf-8-sig"
            )
            for subsystem, mask, req, actual in [
                ("VCU", vm, s["APA_Torque_Request"], s["VCU_IndicatedRealEngTorqWhl"]),
                ("IPB", im, s["APA_Decelerate_Request"], acc),
            ]:
                if subsystem not in subsystems:
                    continue
                pd.DataFrame(
                    event_rows(t, mask, req, actual),
                    columns=[
                        "start_s",
                        "last_sample_s",
                        "duration_s",
                        "samples",
                        "MAE",
                        "max_abs_error",
                    ],
                ).to_csv(
                    output / (path.name + "." + subsystem + ".intervals.csv"),
                    index=False,
                    encoding="utf-8-sig",
                )
            (output / (path.name + ".quality.json")).write_text(
                json.dumps(quality, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            png = path.name + ".longitudinal.png"
            render_plot(
                path, t, s, stats, vm, im, wheel, acc, pressure, body, output / png
            )
            content = "".join(
                "<h3>"
                + k
                + "</h3><p>"
                + html.escape(v["status"])
                + "；有效采样点 "
                + str(v["valid_samples"])
                + "</p>"
                + (
                    " <p>MAE %.3f / RMSE %.3f / P95 %.3f %s</p>"
                    % (
                        v["MAE"],
                        v["RMSE"],
                        v["P95_abs_error"],
                        "Nm" if k == "VCU" else "m/s²",
                    )
                    if v["valid_samples"]
                    else ""
                )
                for k, v in stats.items()
            )
            if perf:
                visible = [
                    {
                        k: r.get(k)
                        for k in [
                            "subsystem",
                            "start_s",
                            "response_ms",
                            "follow_ms",
                            "settling_ms",
                            "overshoot",
                            "steady_abs_error",
                            "status",
                        ]
                    }
                    for r in perf
                ]
                content += "<h3>性能动作测量（估算）</h3>" + pd.DataFrame(
                    visible
                ).to_html(index=False, escape=True, na_rep="不可评估", border=0)
            content += (
                "<details><summary>交互检查与覆盖明细</summary>"
                + pd.DataFrame(checks)
                .fillna("")
                .to_html(index=False, escape=True, border=0)
                + "</details>"
            )
            content += (
                "<p>识别性能动作："
                + str(len(perf))
                + "；交互检查记录："
                + str(len(checks))
                + '</p><p><a href="'
                + html.escape(path.name + ".performance.csv", quote=True)
                + '">性能指标</a> · <a href="'
                + html.escape(path.name + ".rules.csv", quote=True)
                + '">交互规则及覆盖状态</a></p>'
            )
            cards.append(
                "<section><h2>"
                + html.escape(path.name)
                + "</h2>"
                + content
                + '<img src="'
                + html.escape(png, quote=True)
                + '" alt="请求反馈及有效区间曲线"></section>'
            )
        except Exception as exc:
            failures.append({"file": path.name, "error": str(exc)})
            cards.append(
                "<section><h2>"
                + html.escape(path.name)
                + "</h2><p>分析失败："
                + html.escape(str(exc))
                + "</p></section>"
            )
    pd.DataFrame(summaries).to_csv(
        output / "summary.csv", index=False, encoding="utf-8-sig"
    )
    provenance = {
        "channel": channel,
        "step_s": STEP,
        "max_age_s": MAX_AGE,
        "failures": failures,
    }
    if dbc_path:
        provenance.update(
            dbc_name=Path(dbc_path).name,
            dbc_sha256=hashlib.sha256(Path(dbc_path).read_bytes()).hexdigest(),
        )
    (output / "applied_rules.json").write_text(
        json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (output / "run_info.json").write_text(
        json.dumps(provenance, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (output / "说明.txt").write_text(NOTES, encoding="utf-8")
    (output / "report.html").write_text(
        '<!doctype html><meta charset="utf-8"><title>VCU / IPB 规则分析报告</title><style>body{font-family:system-ui;background:#f3f5f8;color:#182436;max-width:1200px;margin:40px auto;padding:20px}section{background:white;padding:24px;margin:24px 0;border-radius:12px}img{width:100%}table{font-size:12px;border-collapse:collapse;display:block;overflow:auto}td,th{padding:8px;border-bottom:1px solid #ddd}details{margin:16px 0}pre{white-space:pre-wrap;line-height:1.7}</style><h1>VCU / IPB 规则分析</h1><p>诊断与规则检查 · 测量方法待实车验证 · 通道 '
        + str(channel)
        + "</p><details><summary>算法与限制（使用前请阅读）</summary><pre>"
        + html.escape(NOTES)
        + "</pre></details>"
        + "".join(cards),
        encoding="utf-8",
    )
    return failures
