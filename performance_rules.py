"""Auditable step/ramp measurements and event checks for longitudinal logs."""

import copy
import json
from pathlib import Path
import numpy as np

DEFAULT_CONFIG = {
    "version": "2026-12-29",
    "limit_source": {
        "VCU": "VCU V1.6 section 4",
        "IPB": "IPB V1.5 section 4; user confirmed latter revision values 2026-12-29",
    },
    "algorithm": {
        "step_s": 0.02,
        "plateau_min_s": 0.4,
        "baseline_min_s": 0.2,
        "onset_fraction": 0.02,
        "plateau_slope_vcu": 5.0,
        "plateau_slope_ipb": 0.05,
        "min_change_vcu": 20.0,
        "min_change_ipb": 0.2,
        "onset_floor_vcu": 2.0,
        "onset_floor_ipb": 0.02,
        "pressure_rise_bar": 1.0,
        "pressure_release_bar": 1.0,
        "event_observation_s": 5.0,
        "zero_torque_tolerance_nm": 2.0,
        "contact_torque_nm": 20.0,
        "measurement_method_validated": False,
    },
    "VCU": {
        "response_ms": 80.0,
        "follow_ms": 200.0,
        "settling_ms": 1000.0,
        "steady_fraction": 0.05,
        "steady_floor": 20.0,
        "overshoot_fraction": 0.1,
        "overshoot_floor": 30.0,
        "rise_rate_nm_s": 2000.0,
        "fall_rate_nm_s": 3000.0,
    },
    "IPB": {
        "response_ms": 150.0,
        "follow_ms": 300.0,
        "settling_ms": 600.0,
        "steady_fraction": 0.05,
        "steady_floor": 0.1,
        "overshoot_fraction": 0.1,
        "overshoot_floor": 0.2,
        "max_gradient_m_s3": 6.0,
    },
    "limitations": [
        "CAN反馈不代表独立测量的机械输出",
        "IPB轮速求导有滤波滞后，延迟与调整时间仅作估算",
        "起始点、平台识别、建压阈值为可配置算法参数，需实车校准",
        "初始已激活状态不计为一次握手",
        "未识别出的试验动作不参与性能判定，不能视为通过",
    ],
}


def load_config(path=None):
    c = copy.deepcopy(DEFAULT_CONFIG)
    if path:
        incoming = json.loads(Path(path).read_text(encoding="utf-8"))
        for k, v in incoming.items():
            if k not in c:
                raise ValueError("Unknown config section: " + k)
            if isinstance(c[k], dict):
                for key, value in v.items():
                    if key not in c[k]:
                        raise ValueError("Unknown config key: " + key)
                    c[k][key] = value
            else:
                c[k] = v
    for section in ("VCU", "IPB", "algorithm"):
        for k, v in c[section].items():
            if k == "measurement_method_validated":
                if not isinstance(v, bool):
                    raise ValueError("measurement_method_validated must be boolean")
            elif not isinstance(v, (float, int)) or not np.isfinite(v) or v <= 0:
                raise ValueError("Invalid positive numeric config: " + k)
    if c["algorithm"]["step_s"] != 0.02:
        raise ValueError("Current alignment grid requires step_s=0.02")
    return c


def runs(mask):
    edges = np.diff(np.r_[False, np.asarray(mask, bool), False].astype(int))
    return list(zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)))


def performance(t, target, actual, valid, kind, config, pressure=None, excluded=None):
    """Pair stable target plateaus within each uninterrupted eligible interval."""
    a = config["algorithm"]
    lim = config[kind]
    dt = a["step_s"]
    out = []
    key = "vcu" if kind == "VCU" else "ipb"
    slope_max = a["plateau_slope_" + key]
    hold = max(2, int(np.ceil(a["plateau_min_s"] / dt)))
    base = max(2, int(np.ceil(a["baseline_min_s"] / dt)))
    good = valid & np.isfinite(target) & np.isfinite(actual)
    for lo, hi in runs(good):
        x = target[lo:hi]
        slope = np.r_[0, np.diff(x) / dt]
        plats = [
            (lo + i, lo + j) for i, j in runs(abs(slope) <= slope_max) if j - i >= hold
        ]
        for (pa, pb), (qa, qb) in zip(plats[:-1], plats[1:]):
            initial = float(np.median(target[max(pa, pb - base) : pb]))
            final = float(np.median(target[qa:qb]))
            change = final - initial
            if abs(change) < a["min_change_" + key]:
                continue
            start = pb
            stable = max(pb, qa - 1)
            end = qb
            direction = np.sign(change)
            tol = max(abs(final) * lim["steady_fraction"], lim["steady_floor"])
            overshoot_limit = max(
                abs(final) * lim["overshoot_fraction"], lim["overshoot_floor"]
            )
            baseline = float(np.median(actual[max(pa, pb - base) : pb]))
            onset = max(a["onset_floor_" + key], abs(change) * a["onset_fraction"])
            responding = np.flatnonzero(
                direction * (actual[start:end] - baseline) >= onset
            )
            inband = abs(actual[stable:end] - final) <= tol
            hits = np.flatnonzero(
                inband
                if kind == "VCU"
                else direction * (actual[stable:end] - final) >= 0
            )
            outside = np.flatnonzero(~inband)
            settle = stable if not len(outside) else stable + int(outside[-1]) + 1
            settled = settle < end and (end - settle) * dt >= a["plateau_min_s"]
            tail = actual[max(stable, end - hold) : end]
            rate = np.diff(actual[start:end]) / dt
            r = {
                "subsystem": kind,
                "start_s": float(t[start]),
                "target_stable_s": float(t[stable]),
                "end_s": float(t[end - 1]),
                "initial_request": initial,
                "final_request": final,
                "direction": "increase" if change > 0 else "decrease",
                "response_ms": (
                    float((t[start + responding[0]] - t[start]) * 1000)
                    if len(responding)
                    else None
                ),
                "follow_ms": (
                    float((t[stable + hits[0]] - t[stable]) * 1000)
                    if len(hits)
                    else None
                ),
                "settling_ms": (
                    float((t[settle] - t[stable]) * 1000) if settled else None
                ),
                "overshoot": float(
                    max(0, np.max(direction * (actual[stable:end] - final)))
                ),
                "steady_abs_error": (
                    float(abs(np.mean(tail) - final)) if settled else None
                ),
                "tail_peak_abs_error": float(np.max(abs(tail - final))),
                "max_abs_rate": float(np.max(abs(rate))) if len(rate) else None,
                "steady_limit": tol,
                "overshoot_limit": overshoot_limit,
                "status": "计算完成，待实车方法验证",
            }
            if excluded is not None and np.any(excluded[start:end]):
                r["status"] = "特殊工况：靠齿力/换档/干预，跳过限值判定"
            request_rate = float(np.max(abs(np.diff(target[start - 1 : end]) / dt)))
            r["request_max_abs_rate"] = request_rate
            if kind == "VCU":
                required = (
                    lim["rise_rate_nm_s"] if change > 0 else lim["fall_rate_nm_s"]
                )
                r["rate_limit"] = required
                r["rate_result"] = (
                    "请求激励不足，不能判断能力"
                    if request_rate < required
                    else (
                        "实测峰值达到能力限值，需专项验证"
                        if r["max_abs_rate"] >= required
                        else "实测峰值未达能力限值，需专项验证"
                    )
                )
            else:
                r["rate_limit"] = lim["max_gradient_m_s3"]
                r["rate_result"] = (
                    "估算梯度在范围内"
                    if r["max_abs_rate"] <= lim["max_gradient_m_s3"]
                    else "估算梯度超范围，需复核滤波影响"
                )
            if kind == "IPB":
                r["estimated_wheel_response_ms"] = r["response_ms"]
                r["response_ms"] = None
                if pressure is not None and np.all(
                    np.isfinite(pressure[max(pa, pb - base) : end])
                ):
                    p0 = float(np.median(pressure[max(pa, pb - base) : pb]))
                    trigger = np.flatnonzero(
                        abs(target[start:end]) - abs(actual[start:end])
                        > a["onset_floor_ipb"]
                    )
                    if len(trigger):
                        ps = start + int(trigger[0])
                        hit = np.flatnonzero(
                            pressure[ps:end] - p0 >= a["pressure_rise_bar"]
                        )
                        if len(hit):
                            r["response_ms"] = float((t[ps + hit[0]] - t[ps]) * 1000)
                r["timing_note"] = (
                    "Td1按压力阈值估算；Td/Ts含100ms轮速拟合滞后，不作为正式验收"
                )
            for metric, limit in [
                ("response_ms", lim["response_ms"]),
                ("follow_ms", lim["follow_ms"]),
                ("settling_ms", lim["settling_ms"]),
                ("overshoot", overshoot_limit),
                ("steady_abs_error", tol),
            ]:
                val = r[metric]
                strict = (kind == "IPB" and metric != "steady_abs_error") or (
                    kind == "VCU" and metric in ("overshoot", "steady_abs_error")
                )
                r[metric + "_limit"] = limit
                r[metric + "_operator"] = "<" if strict else "<="
                if val is None:
                    result = "不可评估：未观测到响应/收敛或缺少信号"
                elif "特殊工况" in r["status"]:
                    result = "特殊工况，未判定"
                else:
                    ok = val < limit if strict else val <= limit
                    result = (
                        "满足限值" if ok else "超出限值"
                    ) + "（算法测量结果，待实车验证）"
                    if kind == "IPB" and metric in (
                        "response_ms",
                        "follow_ms",
                        "settling_ms",
                    ):
                        result += "；延迟估算"
                r[metric + "_result"] = result
            out.append(r)
    return out


def interaction_checks(t, s, config):
    """Observed transitions with finite evidence; observation horizon is not a deadline."""
    dt = 0.02
    window = config["algorithm"]["event_observation_s"]
    out = []

    def get(n):
        return s.get(n, np.full(len(t), np.nan))

    def event(
        rule,
        source,
        trigger_names,
        trigger,
        response_names,
        response,
        reference,
        previous_condition=None,
    ):
        needed = trigger_names + response_names
        if any(not np.isfinite(get(n)).any() for n in needed):
            out.append(
                {
                    "rule": rule,
                    "subsystem": source,
                    "status": "缺少信号，无法评估",
                    "reference": reference,
                }
            )
            return
        events = np.flatnonzero(trigger[1:] & ~trigger[:-1]) + 1
        events = [
            i
            for i in events
            if (previous_condition is None or previous_condition[i - 1])
            and all(np.isfinite(get(n)[i - 1 : i + 1]).all() for n in trigger_names)
        ]
        if not events:
            out.append(
                {
                    "rule": rule,
                    "subsystem": source,
                    "status": "未覆盖：没有观测到触发边沿",
                    "reference": reference,
                }
            )
            return
        for i in events:
            end = min(len(t), i + int(window / dt) + 1)
            finite = np.ones(end - i, bool)
            for n in needed:
                finite &= np.isfinite(get(n)[i:end])
            bad = np.flatnonzero(~finite)
            if len(bad):
                end = i + int(bad[0])
            hits = np.flatnonzero(response[i:end])
            hit = i + int(hits[0]) if len(hits) else None
            status = (
                "已观测到响应；未判定规范时限"
                if hit is not None
                else (
                    "数据中断/日志结束，未观测完整"
                    if end == len(t) or len(bad)
                    else "观察窗口内未响应，需复核"
                )
            )
            out.append(
                {
                    "rule": rule,
                    "subsystem": source,
                    "trigger_s": float(t[i]),
                    "response_s": float(t[hit]) if hit is not None else None,
                    "observed_delay_ms": (
                        float((t[hit] - t[i]) * 1000) if hit is not None else None
                    ),
                    "status": status,
                    "reference": reference,
                }
            )

    apa = get("APA_FunctionModeSts")
    mode = get("APA_IPB_ParkingModeSts")
    vcu = get("HTCU_APA_WorkSts")
    ipb = get("IPB_ParkingWorkSts")
    event(
        "VCU握手",
        "VCU",
        ["APA_FunctionModeSts"],
        apa == 2,
        ["HTCU_APA_WorkSts"],
        vcu == 2,
        "VCU §5.1",
    )
    for m, st, name in [(2, 2, "APA"), (1, 3, "RPA")]:
        event(
            "IPB " + name + "握手",
            "IPB",
            [
                "APA_FunctionModeSts",
                "APA_IPB_ParkingModeSts",
                "APA_Decelerate_Request_Status",
            ],
            (apa == 2) & (mode == m) & (get("APA_Decelerate_Request_Status") == 1),
            ["IPB_ParkingWorkSts"],
            ipb == st,
            "IPB §5.1/5.2",
        )
    for kind, n in [("VCU", "HTCU_APA_WorkSts"), ("IPB", "IPB_ParkingWorkSts")]:
        event(
            kind + "正常退出",
            "" + kind,
            ["APA_FunctionModeSts"],
            apa == 1,
            [n],
            get(n) == 1,
            kind + " §5.1",
        )
    event(
        "Abort后VCU停止响应",
        "VCU",
        ["APA_FunctionModeSts"],
        apa == 5,
        ["VCU_Request_Response"],
        get("VCU_Request_Response") == 0,
        "VCU §5.3",
    )
    event(
        "VCU故障后PAM Abort",
        "VCU",
        ["HTCU_APAFailure"],
        get("HTCU_APAFailure") == 1,
        ["APA_FunctionModeSts"],
        apa == 5,
        "VCU §5.2.1",
    )
    event(
        "IPB故障后PAM Abort",
        "IPB",
        ["IPB_ParkingWorkSts"],
        ipb == 4,
        ["APA_FunctionModeSts"],
        apa == 5,
        "IPB §5.3.1",
    )
    event(
        "Abort后停车",
        "IPB",
        ["APA_FunctionModeSts"],
        apa == 5,
        ["ESP_VehicleStandstill"],
        get("ESP_VehicleStandstill") == 1,
        "IPB §5.6",
    )
    event(
        "Abort后EPB拉起",
        "IPB",
        ["APA_FunctionModeSts"],
        apa == 5,
        ["ESP_EPBStatus"],
        get("ESP_EPBStatus") == 1,
        "IPB §5.6",
    )
    for command, response, name in [(1, 1, "拉起"), (2, 0, "释放")]:
        event(
            "EPB" + name,
            "IPB",
            ["APA_EPBRequest"],
            get("APA_EPBRequest") == command,
            ["ESP_EPBStatus"],
            get("ESP_EPBStatus") == response,
            "IPB §5.1",
        )
    event(
        "Standstill请求后停车",
        "IPB",
        ["APA_Standstill_Req"],
        get("APA_Standstill_Req") == 1,
        ["ESP_VehicleStandstill"],
        get("ESP_VehicleStandstill") == 1,
        "IPB §5.1",
    )
    for command, response in [(1, 0), (2, 7), (3, 6), (4, 5)]:
        event(
            "档位请求映射 " + str(command) + "→" + str(response),
            "VCU",
            ["PAM_ESP_Target_Gear_Request"],
            get("PAM_ESP_Target_Gear_Request") == command,
            ["VCU_GearSelectorReq"],
            get("VCU_GearSelectorReq") == response,
            "VCU §3/5.1",
        )
    gear = get("PAM_ESP_Target_Gear_Request")
    torque = get("APA_Torque_Request")
    changes = (
        np.flatnonzero(
            np.isfinite(gear[1:])
            & np.isfinite(gear[:-1])
            & (gear[1:] != gear[:-1])
            & np.isin(gear[1:], [1, 2, 3, 4])
            & (apa[1:] == 2)
        )
        + 1
    )
    if not len(changes):
        out.append(
            {
                "rule": "换档前撤扭",
                "subsystem": "VCU",
                "status": "未覆盖：没有换档事件",
                "reference": "VCU §3(28)",
            }
        )
    for i in changes:
        vals = torque[max(0, i - 2) : i]
        valid = len(vals) == 2 and np.isfinite(vals).all()
        out.append(
            {
                "rule": "换档前撤扭",
                "subsystem": "VCU",
                "trigger_s": float(t[i]),
                "status": (
                    (
                        "请求扭矩已接近零（容差可配置）"
                        if np.max(abs(vals))
                        <= config["algorithm"]["zero_torque_tolerance_nm"]
                        else "疑似未先撤扭，需复核"
                    )
                    if valid
                    else "缺少触发前数据"
                ),
                "reference": "VCU §3(28)",
            }
        )
    event(
        "动态接管后VCU停止响应",
        "VCU",
        ["APA_FunctionModeSts"],
        apa == 4,
        ["VCU_Request_Response"],
        get("VCU_Request_Response") == 0,
        "VCU §5.4.3",
    )
    event(
        "动态接管后撤销减速度请求",
        "IPB",
        ["APA_FunctionModeSts"],
        apa == 4,
        ["APA_Decelerate_Request_Status"],
        get("APA_Decelerate_Request_Status") == 0,
        "IPB §5.4.3；障碍物例外需人工复核",
    )
    event(
        "IPB故障后紧急制动请求",
        "IPB",
        ["IPB_ParkingWorkSts"],
        ipb == 4,
        ["PAM_FailureBrakeMode", "APA_Decelerate_Request_Status"],
        (get("PAM_FailureBrakeMode") == 2)
        & (get("APA_Decelerate_Request_Status") == 1),
        "IPB §5.3.1",
    )
    event(
        "正常完成前P档",
        "VCU",
        ["APA_FunctionModeSts"],
        apa == 3,
        ["VCU_GearSelectorReq"],
        get("VCU_GearSelectorReq") == 0,
        "VCU §5.1；报告观测时序",
    )
    event(
        "正常完成前EPB",
        "IPB",
        ["APA_FunctionModeSts"],
        apa == 3,
        ["ESP_EPBStatus"],
        get("ESP_EPBStatus") == 1,
        "IPB §5.1；报告观测时序",
    )
    # Standstill release pressure: calibrated pressure proxy, not a claimed valve measurement.
    release = (get("APA_Standstill_Req") == 0) & (get("APA_FunctionModeSts") == 2)
    old = len(out)
    event(
        "起步泄压",
        "IPB",
        ["APA_Standstill_Req", "APA_FunctionModeSts"],
        release,
        ["IPB_PlungerPressure", "IPB_PlungerPressure_Status"],
        (get("IPB_PlungerPressure") <= config["algorithm"]["pressure_release_bar"])
        & (get("IPB_PlungerPressure_Status") == 0),
        "IPB §3(12)",
        previous_condition=get("APA_Standstill_Req") == 1,
    )
    for row in out[old:]:
        row["limit_note"] = "规范200–300ms；压力代理终点阈值需实车标定"
        if row.get("observed_delay_ms") is not None:
            row["screening"] = (
                "≤300ms" if row["observed_delay_ms"] <= 300 else ">300ms，需复核"
            )
    hold = (
        (get("APA_Standstill_Req") == 1)
        & (get("ESP_VehicleStandstill") == 1)
        & np.isin(ipb, [2, 3])
    )
    covered = False
    for lo, hi in runs(hold):
        if lo == 0:
            continue
        if (hi - lo) * dt <= 180:
            continue
        covered = True
        i = lo + int(180 / dt)
        end = min(len(t), i + int(window / dt) + 1)
        vals = get("ESP_EPBStatus")[i:end]
        hits = np.flatnonzero(vals == 1)
        out.append(
            {
                "rule": "180秒保压超时EPB",
                "subsystem": "IPB",
                "trigger_s": float(t[i]),
                "status": (
                    "观测到EPB拉起；需核对是否自主触发"
                    if len(hits)
                    else "未观测到EPB拉起，需复核"
                ),
                "response_s": float(t[i + hits[0]]) if len(hits) else None,
                "reference": "IPB §5.7",
            }
        )
    if not covered:
        out.append(
            {
                "rule": "180秒保压超时EPB",
                "subsystem": "IPB",
                "status": "未覆盖：无完整180秒保压区间",
                "reference": "IPB §5.7",
            }
        )
    # Remaining branches are explicitly catalogued rather than silently reported as passed.
    for rule, reason in [
        ("VCU靠齿力取大", "需车辆靠齿力标定；性能分析已隔离低速小扭矩工况"),
        ("VCU动态握手扭矩/档位跟随", "需确认实际扭矩基准及容差"),
        ("VCU上升/下降速率能力", "已输出实测速率；能力验证需满足激励条件的专项试验"),
        ("IPB动态接管不得自主制动", "需区分障碍物制动例外及驾驶员制动"),
        ("APA/AVP/RPA人为干预分支", "需模式标识、踏板/EPB配置与文档图片中的完整决策表"),
        ("P档/RBU制动冗余", "需车型RBU配置及触发故障证据"),
        ("通信异常退出", "日志缺帧不等于ECU接收异常；需接收端诊断或故障注入证据"),
        ("制动能量回收/蠕行禁用", "需控制器内部状态或可验证的独立反馈"),
        ("目标距离优化/紧急制动优先级", "需并发请求及实际执行来源证据"),
    ]:
        out.append(
            {
                "rule": rule,
                "subsystem": "VCU/IPB",
                "status": "条件待补充，未自动判定",
                "reason": reason,
            }
        )
    return out


def write_extended(output, name, t, s, vm, im, wheel, acc, pressure, config, subsystems=("VCU","IPB")):
    import pandas as pd

    out = Path(output)
    torque = s["APA_Torque_Request"]
    actual = s["VCU_IndicatedRealEngTorqWhl"]
    special = (wheel < 1) & (abs(torque) <= config["algorithm"]["contact_torque_nm"])
    special |= ~np.isfinite(wheel)
    v = performance(t, torque, actual, vm, "VCU", config, excluded=special) if "VCU" in subsystems else []
    pm = (
        (s["APA_Decelerate_Request_Status"] == 1)
        & (s["APA_FunctionModeSts"] == 2)
        & np.isin(s["IPB_ParkingWorkSts"], [2, 3])
        & (s["APA_Decelerate_Request"] <= 0)
        & (wheel >= 1)
    )
    p = performance(
        t, s["APA_Decelerate_Request"], acc, pm, "IPB", config, pressure=pressure
    )
    if "IPB" not in subsystems:
        p=[]
    rules = [r for r in interaction_checks(t, s, config) if r.get("subsystem") in subsystems or r.get("subsystem")=="VCU/IPB" and len(subsystems)==2]
    cols = ["subsystem", "start_s", "target_stable_s", "end_s", "status"]
    (
        pd.DataFrame(v + p).to_csv(
            out / (name + ".performance.csv"), index=False, encoding="utf-8-sig"
        )
        if v or p
        else pd.DataFrame(columns=cols).to_csv(
            out / (name + ".performance.csv"), index=False, encoding="utf-8-sig"
        )
    )
    pd.DataFrame(rules).to_csv(
        out / (name + ".rules.csv"), index=False, encoding="utf-8-sig"
    )
    # JSON preserves null measurements and complete configuration without CSV type ambiguity.
    (out / (name + ".analysis.json")).write_text(
        json.dumps(
            {"performance": v + p, "rules": rules}, ensure_ascii=False, indent=2
        ),
        encoding="utf-8",
    )
    return v + p, rules
