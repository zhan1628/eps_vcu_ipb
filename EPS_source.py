"""Recovered readable EPS functions; see README for validation status."""

import matplotlib

matplotlib.use("Agg")
import os
import re
import sys
import csv
import time
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from decimal import Decimal, ROUND_HALF_UP
from matplotlib.lines import Line2D
from openpyxl import Workbook
from openpyxl.styles import Font, Alignment, Border, Side, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.drawing.image import Image
from pathlib import Path

_num_pat = re.compile(r"[-+]?\d+(?:\.\d+)?")


def signal_reader(column, ID, Chn=None):
    txtfiles = os.listdir()
    target_id = "ID_" + ID + "_"
    txtfname = [f for f in txtfiles if target_id in f]
    with open(txtfname[0], "r") as f:
        f.readline()
        data_src = f.readlines()
        n_row = len(data_src)
        if n_row == 0:
            return
        else:
            data_read = np.zeros((n_row, len(column)))
            if Chn is None:
                line_content1 = re.split(" +", data_src[0])
                line_content2 = re.split(" +", data_src[1])
                chn1 = int(line_content1[1])
                t1 = float(line_content1[0])
                chn2 = int(line_content2[1])
                t2 = float(line_content2[0])
                if chn1 == chn2:
                    Chn = chn1
                else:
                    if t2 - t1 > 0.005:
                        Chn = chn2
                    else:
                        Chn = chn1
            data_id = 0
            for j in range(n_row):
                line_content = re.split(" +", data_src[j])
                if int(line_content[1]) == Chn:
                    for k in range(len(column)):
                        data_read[data_id, k] = float(line_content[column[k]])
                    data_id += 1
    return data_read[:data_id, :]


def data_segment(data_command, resolution=0.004):
    if len(data_command) < 20:
        raise ValueError("Wrong input data for data_segment function!!!")
    else:
        ID = []
        for k in range(len(data_command) - 2):
            if abs(data_command[k] - data_command[k + 1]) > resolution:
                ID.append(k)
        Index_to_remove = []
        for j in range(len(ID) - 2, 0, (-1)):
            if ID[j] - ID[j - 1] < 12 and ID[j + 1] - ID[j] < 12:
                Index_to_remove.append(j)
        for m in Index_to_remove:
            del ID[m]
        return ID


def Data_Plot(
    blfname,
    data_x1,
    data_y1,
    data_x2=None,
    data_y2=None,
    data_x3=None,
    data_y3=None,
    data_x4=None,
    data_y4=None,
):
    fig, Axis = plt.subplots(figsize=(10, 6))
    Axis.scatter(
        data_x1, data_y1, label="Target", color="red", alpha=0.7, s=5, edgecolors="none"
    )
    Axis.plot(data_x1, data_y1, color="red", alpha=0.7, linewidth=1)
    if data_y2 is not None and data_x2 is not None:
        Axis.scatter(
            data_x2,
            data_y2,
            label="Actual",
            color="blue",
            alpha=0.7,
            s=5,
            edgecolors="none",
        )
        Axis.plot(data_x2, data_y2, color="blue", alpha=0.7, linewidth=1)
    Axis.set_ylabel("Target/Actual Values", color="black")
    Axis.grid(True, linestyle="--", alpha=0.7)
    if data_y3 is not None and data_x3 is not None:
        ax3 = Axis.twinx()
        ax3.spines["right"].set_position(("axes", 1))
        ax3.spines["left"].set_visible(False)
        ax3.scatter(
            data_x3,
            data_y3,
            label="Speed",
            color="green",
            alpha=0.7,
            marker="*",
            s=5,
            edgecolors="none",
        )
        ax3.plot(data_x3, data_y3, color="green", alpha=0.7, linewidth=1)
        ax3.set_ylabel("Speed-kph", color="green", fontsize=12)
    if data_y4 is not None and data_x4 is not None:
        ax4 = Axis.twinx()
        ax4.spines["right"].set_position(("axes", 1.1))
        ax4.plot(
            data_x4, data_y4, label="IFUAORFG", color="orange", alpha=0.7, linewidth=1
        )
        ax4.set_ylabel("", color="orange", fontsize=12)
        fixed_y = data_y4[0]
        ax4.set_yticks([fixed_y])
        ax4.tick_params(axis="y", colors="orange")
        ax4.spines["right"].set_color("orange")
        ax4.text(
            0.1,
            0.52,
            f"IFUAORFG = {fixed_y:.1f}",
            transform=ax4.transAxes,
            fontsize=12,
            color="orange",
            weight="bold",
            va="center",
            ha="left",
        )
    legend_elements = [
        Line2D([0], [0], color="red", lw=2, label="Target"),
        (
            Line2D([0], [0], color="blue", lw=2, label="Actual")
            if data_y2 is not None
            else None
        ),
        (
            Line2D([0], [0], color="green", lw=2, label="Speed-kph")
            if data_y3 is not None
            else None
        ),
        (
            Line2D([0], [0], color="orange", lw=2, label="IFUAORFG")
            if data_y4 is not None
            else None
        ),
    ]
    legend_elements = [e for e in legend_elements if e is not None]
    Axis.legend(handles=legend_elements, loc="upper right", fontsize=12)
    plt.suptitle(blfname, fontsize=14, fontweight="bold")
    plt.tight_layout()
    plt.draw()
    plt.show(block=False)
    plt.pause(0.8)
    try:
        plt.savefig(f"{blfname}.png", dpi=300, bbox_inches="tight")
    except Exception as e:
        print(f"图片保存失败：{str(e)}")
    finally:
        plt.close(fig)


def TrapezoidWave(
    Comd,
    Actu,
    StartID,
    RampstopID,
    StopID,
    Tdl_threshold,
    Ess_threshold,
    Tfol_mode=0,
    kk=None,
):
    global Tfol_temp
    StartA, TargetA = Comd[StartID, 1], Comd[StopID, 1]
    Tdelay = Tfol = Efol = Overshoot = Ts = Ess = Tfol_stop = 0
    AID = StartID
    for i in range(len(Actu)):
        if Actu[i, 0] > Comd[StartID + 1, 0]:
            AID = i
            break
    k = AID + 1
    if TargetA > StartA:
        while Actu[k, 0] < Comd[RampstopID, 0]:
            if (
                Actu[k, 1] - Actu[AID, 1] > Tdl_threshold
                and Actu[k + 1, 1] >= Actu[k, 1]
            ):
                break
            k += 1
    else:
        while Actu[k, 0] < Comd[RampstopID, 0]:
            if (
                Actu[AID, 1] - Actu[k, 1] > Tdl_threshold
                and Actu[k, 1] >= Actu[k + 1, 1]
            ):
                break
            k += 1
    Tdelay = (Actu[k, 0] - Comd[StartID + 1, 0]) * 1000
    print(f"请求时刻：{Comd[StartID + 1, 0]:.3f}s")
    print(f"开始响应时刻：{Actu[k, 0]:.3f} s")
    print(f"响应延迟：{Tdelay:.3f} ms")
    Tfol_ID = Efol_ID = k
    Tfol_sum = Tfol_count = 0
    if Tfol_mode == 0:
        Tfol_stop = Comd[RampstopID, 0]
    elif Tfol_mode == 1:
        for i in range(len(Actu)):
            if abs(Comd[i, 1] - TargetA) < Ess_threshold:
                Tfol_stop = Comd[i, 0]
                break
    else:
        raise ValueError("Wrong Tfol_mode input, please check!!!")
    if Tfol_stop == 0:
        raise ValueError("未进入稳态误差范围内!!!")
    while Actu[k, 0] < Tfol_stop:
        for i in range(StartID + 1, RampstopID + 1):
            if Comd[i, 0] > Actu[k, 0]:
                Efol_temp = abs(Comd[i - 1, 1] - Actu[k, 1])
                break
        if Efol_temp > Efol:
            Efol, Efol_ID = Efol_temp, k
        if TargetA > StartA:
            for j in range(StartID + 1, RampstopID + 1):
                if Comd[j, 1] >= Actu[k, 1]:
                    Tfol_temp = abs(Actu[k, 0] - Comd[j, 0]) * 1000
                    break
        else:
            for j in range(StartID + 1, RampstopID + 1):
                if Comd[j, 1] <= Actu[k, 1]:
                    Tfol_temp = abs(Actu[k, 0] - Comd[j, 0]) * 1000
                    break
        if Tfol_temp > Tfol:
            Tfol, Tfol_ID = Tfol_temp, k
        Tfol_sum += Tfol_temp
        Tfol_count += 1
        k += 1
    Tfol_avg = Tfol_sum / Tfol_count if Tfol_count > 0 else 0
    print(f"跟踪误差：{Efol:.3f} ")
    print(f"跟踪误差最大时刻：{Actu[Efol_ID, 0]:.3f} s")
    print(f"跟踪延迟最大值：{Tfol:.3f} ms")
    print(f"跟踪延迟平均值：{Tfol_avg:.3f} ms")
    print(f"跟踪延迟最大时刻：{Actu[Tfol_ID, 0]:.3f} s")
    if TargetA > StartA:
        while k < len(Actu) - 1 and Actu[k, 0] < Comd[StopID, 0]:
            if abs(Actu[k, 1] - TargetA) > Ess_threshold:
                Ts = (Actu[k + 1, 0] - Comd[RampstopID, 0]) * 1000
            if Actu[k, 1] - TargetA > Overshoot:
                Overshoot = Actu[k, 1] - TargetA
            k += 1
    else:
        while k < len(Actu) - 1 and Actu[k, 0] < Comd[StopID, 0]:
            if abs(Actu[k, 1] - TargetA) > Ess_threshold:
                Ts = (Actu[k + 1, 0] - Comd[RampstopID, 0]) * 1000
            if TargetA - Actu[k, 1] > Overshoot:
                Overshoot = TargetA - Actu[k, 1]
            k += 1
    kk = abs(StartA - TargetA) / abs(Comd[StartID, 0] - Comd[RampstopID, 0])
    print(f"超调量：{Overshoot:.3f} ")
    print(f"调整时间：{Ts:.3f} ms")
    for i in range(25):
        Ess += abs(Actu[k - i - 1, 1] - TargetA)
    Ess /= 25
    print(f"稳态误差：{Ess:.3f} ")
    return [
        round(StartA, 1),
        round(TargetA, 1),
        round(Tdelay, 1),
        round(Tfol_avg, 1),
        round(Tfol, 1),
        round(Overshoot, 3),
        round(Ts, 1),
        round(Ess, 3),
    ]


def TrapezoidWave_Ax(
    Comd,
    Actu,
    StartID,
    RampstopID,
    StopID,
    Tdl_threshold,
    Ess_threshold,
    Speed=None,
    Tfol_mode=0,
):
    StartA = Comd[StartID, 1]
    TargetA = Comd[StopID, 1]
    Tdelay = Tfol = Efol = Overshoot = Ts = Ess = 0
    T_ramp_start = Comd[StartID + 1, 0]
    T_platform_start = Comd[RampstopID, 0]
    T_platform_end = Comd[StopID, 0]
    T_stop_moment = None
    if Speed is not None:
        for i in range(len(Speed) - 1):
            if Speed[i, 0] > T_ramp_start and Speed[i + 1, 1] < Speed[i, 1] < 2:
                T_stop_moment = Speed[i, 0]
                print(f"检测到【刹停】事件，时刻: {T_stop_moment:.3f} s")
                break
    AID = StartID
    for i in range(len(Actu)):
        if Actu[i, 0] > T_ramp_start:
            AID = i
            break
    Tdelay_search_end = T_platform_start
    if T_stop_moment is not None and T_stop_moment < Tdelay_search_end:
        Tdelay_search_end = T_stop_moment
    k = AID + 1
    response_found = False
    if TargetA > StartA:
        while k < len(Actu) - 1 and Actu[k, 0] < Tdelay_search_end:
            if Actu[k, 1] - Actu[AID, 1] > Tdl_threshold:
                response_found = True
                break
            k += 1
    else:
        while k < len(Actu) - 1 and Actu[k, 0] < Tdelay_search_end:
            if Actu[AID, 1] - Actu[k, 1] > Tdl_threshold:
                response_found = True
                break
            k += 1
    if not response_found:
        print("【警告】在系统可识别的响应开始前，车辆已刹停。")
        return [StartA, round(TargetA, 2), "-", "-", "-", "-", "-", "-"]
    Tdelay = (Actu[k, 0] - T_ramp_start) * 1000
    print(
        f"请求时刻: {T_ramp_start:.3f} s  开始响应: {Actu[k,0]:.3f} s  响应延迟: {Tdelay:.3f} ms"
    )
    Tfol = Tdelay
    Efol = 0.0
    Efol_max_time = Tfol_max_time = Actu[k, 0] if k < len(Actu) else 0
    Tfol_stop_time = T_platform_start
    if T_stop_moment is not None and T_stop_moment < Tfol_stop_time:
        Tfol_stop_time = T_stop_moment
    fol_k = k
    while fol_k < len(Actu) and Actu[fol_k, 0] < Tfol_stop_time:
        for i in range(StartID + 1, RampstopID + 1):
            if Comd[i, 0] > Actu[fol_k, 0]:
                et = abs(Comd[i - 1, 1] - Actu[fol_k, 1])
                if et > Efol:
                    Efol = et
                    Efol_max_time = Actu[fol_k, 0]
                break
        Tfol_temp = 0
        if TargetA > StartA:
            for j in range(StartID + 1, RampstopID + 1):
                if Comd[j, 1] >= Actu[fol_k, 1]:
                    Tfol_temp = abs(Actu[fol_k, 0] - Comd[j, 0]) * 1000
                    break
        else:
            for j in range(StartID + 1, RampstopID + 1):
                if Comd[j, 1] <= Actu[fol_k, 1]:
                    Tfol_temp = abs(Actu[fol_k, 0] - Comd[j, 0]) * 1000
                    break
        if Tfol_temp > Tfol:
            Tfol = Tfol_temp
            Tfol_max_time = Actu[fol_k, 0]
        fol_k += 1
    print(f"跟踪误差: {Efol:.3f}  跟踪延迟: {Tfol:.3f} ms")
    search_end_time = T_platform_end
    if T_stop_moment is not None and T_stop_moment < search_end_time:
        search_end_time = T_stop_moment
    if T_stop_moment is not None and T_stop_moment <= T_platform_start:
        Overshoot = Ts = "刹停"
    else:
        peak_a, valley_a = -np.inf, np.inf
        idx = k
        while idx < len(Actu) and Actu[idx, 0] <= search_end_time:
            v = Actu[idx, 1]
            if v > peak_a:
                peak_a = v
            if v < valley_a:
                valley_a = v
            idx += 1
        Overshoot = peak_a - TargetA if TargetA > StartA else TargetA - valley_a
        Ts = 0.0
        idx = k
        while idx < len(Actu) and Actu[idx, 0] <= search_end_time:
            if Actu[idx, 0] >= T_platform_start:
                if abs(Actu[idx, 1] - TargetA) > Ess_threshold:
                    Ts = (Actu[idx, 0] - T_platform_start) * 1000
            idx += 1
    T_mid = (T_platform_start + T_platform_end) / 2
    ess_end = T_platform_end
    if T_stop_moment is not None and T_stop_moment < ess_end:
        ess_end = T_stop_moment
    if T_stop_moment is not None and T_stop_moment <= T_mid and TargetA < 0:
        Ess = "刹停"
    else:
        Ess_sum = 0.0
        Ess_count = 0
        idx = k
        while idx < len(Actu) and Actu[idx, 0] < T_mid:
            idx += 1
        while idx < len(Actu) and Actu[idx, 0] <= ess_end:
            Ess_sum += Actu[idx, 1] - TargetA if TargetA > 0 else TargetA - Actu[idx, 1]
            Ess_count += 1
            idx += 1
        Ess = Ess_sum / Ess_count if Ess_count > 0 else 0.0
    Ov_out = "-" if isinstance(Overshoot, str) else round(Overshoot, 2)
    Ts_out = "-" if isinstance(Ts, str) else round(Ts, 1)
    Es_out = "-" if isinstance(Ess, str) else round(Ess, 2)
    return [
        StartA,
        round(TargetA, 2),
        round(Tdelay, 1),
        round(Tfol, 1),
        round(Efol, 2),
        Ov_out,
        Ts_out,
        Es_out,
    ]


def sig_trim_f(data_src, Flag_col, Flag_val):
    rem_id = 0
    for i in range(len(data_src)):
        if int(data_src[i, Flag_col]) == Flag_val:
            rem_id = i
            break
    if rem_id > 0:
        data_src = np.delete(data_src, np.s_[:rem_id], 0)
    rem_id = len(data_src) - 1
    for i in range(len(data_src)):
        if int(data_src[i, Flag_col]) != Flag_val:
            rem_id = i - 1
            break
    if rem_id <= len(data_src) - 1:
        data_src = np.delete(data_src, np.s_[rem_id:], 0)
    return data_src


def sig_trim_t(data_src, start_t=None, stop_t=None):
    rem_id_st, rem_id_sp = 0, len(data_src) - 1
    if start_t is None and stop_t is None:
        raise ValueError("Wrong input value, please check!!!")
    if start_t is not None:
        for i in range(len(data_src)):
            if data_src[i, 0] >= start_t:
                rem_id_st = i
                break
    if stop_t is not None:
        for i in range(len(data_src)):
            if data_src[i, 0] >= stop_t:
                rem_id_sp = i
                break
    Mask = np.ones(len(data_src), dtype=bool)
    Mask[:rem_id_st] = False
    Mask[rem_id_sp:] = False
    return data_src[Mask]


def calculate_score(category, score_type, *args, **kwargs):
    category = category.upper()
    if category not in ["AX", "EPS", "TRQ"]:
        raise ValueError(f"不支持的主类别：{category}")
    else:
        if category in ("EPS", "TRQ"):
            subtype = kwargs.get("subtype")
            if subtype not in ("Big", "Small"):
                raise ValueError(f"{category}必须指定subtype为'Big'或'Small'")
        else:
            subtype = None
        max_ratio = 1.3
        is_apa = kwargs.get("is_apa", False) if category == "EPS" else False
        if category == "EPS":
            if score_type == "Tdl":
                slope, value = (float(args[0]), float(args[1]))
            else:
                if score_type == "Td_fol":
                    slope, value = (float(args[0]), float(args[1]))
                else:
                    if score_type == "ess_fol":
                        slope, value = (float(args[0]), float(args[1]))
                    else:
                        if score_type == "overshoot":
                            value, slope = (float(args[0]), float(args[1]))
                        else:
                            if score_type == "ess_thr":
                                value = float(args[0])
                            else:
                                if score_type == "Ts":
                                    value = float(args[0])
                                else:
                                    raise ValueError(
                                        f"EPS不支持的评分类型：{score_type}"
                                    )
        else:
            if category == "TRQ":
                value, slope, delta_areq = (
                    float(args[0]),
                    float(args[1]),
                    float(args[2]),
                )
            else:
                value, slope, delta_areq = (
                    float(args[0]),
                    float(args[1]),
                    float(args[2]),
                )
        if category == "EPS":
            if score_type == "Tdl":
                limit = (
                    80
                    if is_apa
                    else 80 if slope > 10 else 120 if 2 < slope <= 10 else 150
                )
            else:
                if score_type == "Td_fol":
                    limit = (
                        150
                        if is_apa
                        else 100 if slope > 10 else 150 if 2 < slope <= 10 else 180
                    )
                else:
                    if score_type == "ess_fol":
                        limit = 0.2 * slope
                    else:
                        if score_type == "overshoot":
                            limit = (
                                min(2, 0.05 * slope)
                                if subtype == "Big"
                                else min(0.16, 0.05 * slope)
                            )
                        else:
                            if score_type == "ess_thr":
                                limit = (
                                    (1.0 if is_apa else 0.3)
                                    if subtype == "Big"
                                    else 0.02 if is_apa else 0.08
                                )
                            else:
                                if score_type == "Ts":
                                    limit = 500 if is_apa else 200
        else:
            if category == "TRQ":
                overshoot_th = (
                    max(200, 0.1 * delta_areq)
                    if subtype == "Big"
                    else max(10, 0.1 * delta_areq)
                )
                limits_map = dict(
                    Tdl=100,
                    Td_fol=120,
                    ess_fol=0.2 * slope,
                    overshoot=overshoot_th,
                    Ts=250,
                    overshoot_half=overshoot_th / 2,
                )
                if score_type not in limits_map:
                    raise ValueError(f"TRQ不支持的评分类型：{score_type}")
                else:
                    limit = limits_map[score_type]
            else:
                overshoot_th = max(0.2, 0.1 * delta_areq)
                limits_map = dict(
                    Tdl=300,
                    Td_fol=350,
                    ess_fol=0.2 * slope,
                    overshoot=overshoot_th,
                    Ts=800,
                    overshoot_half=overshoot_th / 2,
                )
                if score_type not in limits_map:
                    raise ValueError(f"AX不支持的评分类型：{score_type}")
                else:
                    limit = limits_map[score_type]
        if value <= limit:
            score = 100.0
        else:
            if value <= max_ratio * limit:
                exceed_ratio = (value - limit) / limit
                score = 100.0 * (1 - exceed_ratio / (max_ratio - 1))
            else:
                score = 0.0
        return round(score, 1)


def round_half_up_num(x, ndigits=0):
    try:
        d = Decimal(str(x))
        quant = Decimal("1e{}".format(-ndigits))
        return float(d.quantize(quant, rounding=ROUND_HALF_UP))
    except Exception:
        return x


def a_sort_value(a):
    try:
        v = float(a)
    except Exception:
        return float("inf")
    return round_half_up_num(v / 10.0) * 10 if v > 10 else round_half_up_num(v, 0)


def a_output_value(a):
    v = a_sort_value(a)
    try:
        return int(round_half_up_num(v, 0))
    except Exception:
        return a


def b_sort_value(b):
    try:
        return round_half_up_num(float(b), 0)
    except Exception:
        return float("inf")


def extract_num_after_underscore(k_str, underscore_index):
    s = "" if k_str is None else str(k_str)
    parts = s.split("_")
    if len(parts) <= underscore_index:
        return np.nan
    m = _num_pat.search(parts[underscore_index])
    if not m:
        return np.nan
    try:
        return float(m.group(0))
    except Exception:
        return np.nan


def k_first_token(k_str):
    s = "" if k_str is None else str(k_str)
    return s.split("_")[0] if "_" in s else s


def natural_key_str(s, pad=10):
    s = "" if s is None else str(s)
    return re.sub("\\d+", lambda m: m.group(0).zfill(pad), s.lower())


def estimate_col_width_pixels(ws, col_idx):
    width = ws.column_dimensions[get_column_letter(col_idx)].width or 8.43
    return int(width * 7 + 5)


def pixels_to_col_width(pixels):
    return max(1.0, (pixels - 5.0) / 7.0)


def get_row_height_points(ws, row_idx):
    h = ws.row_dimensions[row_idx].height
    return float(h if h is not None else 15.0)


def points_to_pixels(pt):
    return pt * 96.0 / 72.0


def insert_img_fit_merged(ws, start_row, end_row, col_idx, img_path, margin_px=6):
    target_w_px = estimate_col_width_pixels(ws, col_idx)
    total_h_pt = sum(
        (get_row_height_points(ws, r) for r in range(start_row, end_row + 1))
    )
    target_h_px = int(points_to_pixels(total_h_pt))
    img = Image(img_path)
    scale = min(
        max(1, target_w_px - margin_px) / float(img.width),
        max(1, target_h_px - margin_px) / float(img.height),
    )
    scale = max(scale, 0.01)
    img.width, img.height = (int(img.width * scale), int(img.height * scale))
    ws.add_image(img, f"{get_column_letter(col_idx)}{start_row}")
    return True


def insert_img_fit_single(ws, row, col_idx, img_path, margin_px=6):
    target_w_px = estimate_col_width_pixels(ws, col_idx)
    target_h_px = int(points_to_pixels(get_row_height_points(ws, row)))
    img = Image(img_path)
    scale = min(
        max(1, target_w_px - margin_px) / float(img.width),
        max(1, target_h_px - margin_px) / float(img.height),
    )
    scale = max(scale, 0.01)
    img.width, img.height = (int(img.width * scale), int(img.height * scale))
    ws.add_image(img, f"{get_column_letter(col_idx)}{row}")
    return True


def find_equal_runs(values, treat_empty_as_break=True):
    runs, n = [], len(values)

    def is_empty(v):
        return v is None or (isinstance(v, str) and v == "")

    i = 0
    while i < n:
        if treat_empty_as_break and is_empty(values[i]):
            i += 1
            continue
        j = i + 1
        while (
            j < n
            and values[j] == values[i]
            and not (treat_empty_as_break and is_empty(values[j]))
        ):
            j += 1
        if j - i >= 2:
            runs.append((i, j - 1))
        i = j
    return runs


# Six scores are used directly: larger values always indicate better performance.
RADAR_METRICS = (
    ("Tdl得分", "响应延迟", "Response delay"),
    ("Td_fol得分", "跟随延迟", "Tracking delay"),
    ("ess_fol得分", "跟随延迟最大值", "Max tracking delay"),
    ("overshoot得分", "超调量", "Overshoot"),
    ("ess_thr得分", "稳态误差", "Steady-state error"),
    ("Ts得分", "调整时间", "Settling time"),
)


def radar_score_values(group):
    """Return validated scores in display order; never rescale physical values."""
    scores = (
        group[[metric[0] for metric in RADAR_METRICS]]
        .apply(pd.to_numeric, errors="raise")
        .to_numpy(dtype=float)
    )
    if not np.isfinite(scores).all() or ((scores < 0) | (scores > 100)).any():
        raise ValueError("雷达图要求六项得分均为 0～100 的有限数值")
    return scores


def render_score_radar(filename, group, image_path):
    """One hexagonal radar per BLF, overlaying every result segment."""
    from matplotlib import font_manager

    scores = radar_score_values(group)
    available = {font.name for font in font_manager.fontManager.ttflist}
    font = next(
        (
            name
            for name in (
                "Microsoft YaHei",
                "SimHei",
                "PingFang SC",
                "Heiti SC",
                "Noto Sans CJK SC",
                "Arial Unicode MS",
            )
            if name in available
        ),
        "DejaVu Sans",
    )
    chinese = font != "DejaVu Sans"
    labels = [m[1] if chinese else m[2] for m in RADAR_METRICS]
    colors = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#56B4E9"]
    styles = ["-", "--", "-.", ":"]
    theta = np.pi / 2 - np.arange(6) * 2 * np.pi / 6
    unit = np.column_stack((np.cos(theta), np.sin(theta)))
    with plt.rc_context({"font.family": font, "axes.unicode_minus": False}):
        fig, ax = plt.subplots(figsize=(10, 8), facecolor="#F7F9FC")
        try:
            fig.subplots_adjust(left=0.16, right=0.84, top=0.82, bottom=0.22)
            ax.set_facecolor("#F7F9FC")
            for level in (20, 40, 60, 80, 100):
                ring = np.vstack((unit, unit[0])) * level / 100
                ax.plot(
                    ring[:, 0], ring[:, 1], color="#D4DCE7", linewidth=0.9, zorder=1
                )
                ax.text(
                    0.025,
                    level / 100,
                    str(level),
                    color="#738195",
                    fontsize=9,
                    va="center",
                    zorder=5,
                )
            for point, label in zip(unit, labels):
                ax.plot([0, point[0]], [0, point[1]], color="#D4DCE7", lw=0.8, zorder=1)
                ax.text(
                    point[0] * 1.22,
                    point[1] * 1.16,
                    label,
                    ha="center",
                    va="center",
                    fontsize=12,
                    color="#26354B",
                )
            ax.text(0.025, 0, "0", fontsize=9, color="#738195")
            handles = []
            for index, ((_, row), values) in enumerate(zip(group.iterrows(), scores)):
                vertices = unit * (values[:, None] / 100)
                closed = np.vstack((vertices, vertices[0]))
                color = colors[index % len(colors)]
                ax.fill(closed[:, 0], closed[:, 1], color=color, alpha=0.10, zorder=2)
                (line,) = ax.plot(
                    closed[:, 0],
                    closed[:, 1],
                    color=color,
                    lw=2.1,
                    linestyle=styles[index % len(styles)],
                    marker="o",
                    markersize=4.5,
                    zorder=3,
                )
                start, target = float(row["起始角度"]), float(row["目标角度"])
                overall = float(row["综合得分"])
                label = (
                    f"第{index+1}段  {start:g}° → {target:g}°  |  综合 {overall:g}分"
                    if chinese
                    else f"Segment {index+1}: {start:g}° → {target:g}° | Overall {overall:g}"
                )
                line.set_label(label)
                handles.append(line)
            ax.set_aspect("equal")
            ax.set_xlim(-1.48, 1.48)
            ax.set_ylim(-1.3, 1.3)
            ax.axis("off")
            fig.text(
                0.07,
                0.94,
                "EPS 六维性能评价" if chinese else "EPS performance radar",
                fontsize=21,
                weight="bold",
                color="#172B49",
            )
            fig.text(0.07, 0.90, str(filename), fontsize=10, color="#53647A")
            fig.text(
                0.07,
                0.865,
                (
                    "得分 0–100 · 越靠外表现越好"
                    if chinese
                    else "Scores 0–100 · Higher is better"
                ),
                fontsize=11,
                color="#53647A",
            )
            fig.legend(
                handles=handles,
                loc="lower center",
                bbox_to_anchor=(0.5, 0.055),
                frameon=False,
                fontsize=10,
                ncol=1 if len(handles) <= 4 else 2,
            )
            fig.text(
                0.5,
                0.025,
                (
                    "曲线重合表示六项得分相同；填充区域仅辅助比较，不代替综合评分。"
                    if chinese
                    else "Identical scores overlap. Filled area is not the overall score."
                ),
                ha="center",
                fontsize=9,
                color="#738195",
            )
            fig.savefig(image_path, dpi=160, facecolor=fig.get_facecolor())
        finally:
            plt.close(fig)


def add_radar_report(df, wb, output_directory):
    """Add score tables and readable-sized charts on a dedicated Excel sheet."""
    required = ["filename", "起始角度", "目标角度", "综合得分"] + [
        m[0] for m in RADAR_METRICS
    ]
    missing = [name for name in required if name not in df.columns]
    if missing:
        # process_csv also supports older/non-EPS CSV layouts; retain that behavior.
        return []
    if df.empty:
        return []
    ws = wb.create_sheet("六维雷达图")
    ws.sheet_view.showGridLines = False
    ws.freeze_panes = "A4"
    for col in range(1, 11):
        ws.column_dimensions[get_column_letter(col)].width = 15
    ws.merge_cells("A1:J1")
    ws["A1"] = "EPS 六维得分雷达图（0～100分，越高越好）"
    ws["A1"].font = Font(name="Microsoft YaHei", size=16, bold=True, color="172B49")
    ws.merge_cells("A2:J2")
    ws["A2"] = (
        "每个日志叠加各段结果；曲线重合表示评分相同。沿用原有评分规则，面积不作为新评分。"
    )
    ws["A2"].font = Font(name="Microsoft YaHei", size=10, color="53647A")
    images = []
    row_number = 4
    for filename, group in df.groupby("filename", sort=False, dropna=False):
        radar_score_values(group)
        ws.merge_cells(
            start_row=row_number, start_column=1, end_row=row_number, end_column=10
        )
        title = ws.cell(row_number, 1, str(filename))
        title.font = Font(name="Microsoft YaHei", size=12, bold=True, color="172B49")
        headers = (
            ["段次", "起始角度(°)", "目标角度(°)"]
            + [m[1] + "得分" for m in RADAR_METRICS]
            + ["综合得分"]
        )
        for col, header in enumerate(headers, 1):
            cell = ws.cell(row_number + 1, col, header)
            cell.fill = PatternFill("solid", fgColor="E7EEF7")
            cell.font = Font(name="Microsoft YaHei", size=10, bold=True)
            cell.alignment = Alignment(
                horizontal="center", vertical="center", wrap_text=True
            )
        ws.row_dimensions[row_number + 1].height = 32
        for index, (_, data) in enumerate(group.iterrows(), 1):
            values = (
                [index, float(data["起始角度"]), float(data["目标角度"])]
                + [float(data[m[0]]) for m in RADAR_METRICS]
                + [float(data["综合得分"])]
            )
            for col, value in enumerate(values, 1):
                cell = ws.cell(row_number + 1 + index, col, value)
                cell.alignment = Alignment(horizontal="center")
                cell.number_format = "0.0"
        # Keep the existing waveform filename untouched.
        safe_name = str(filename).replace("\\", "/").rsplit("/", 1)[-1]
        safe_name = re.sub(r'[<>:"|?*\x00-\x1f]', "_", safe_name)
        image_path = Path(output_directory) / f"{safe_name}.radar.png"
        render_score_radar(filename, group, image_path)
        picture = Image(str(image_path))
        picture.width, picture.height = 900, 720
        anchor_row = row_number + len(group) + 3
        ws.add_image(picture, f"A{anchor_row}")
        for r in range(anchor_row, anchor_row + 37):
            ws.row_dimensions[r].height = 15
        images.append(image_path)
        row_number = anchor_row + 39
    return images


def process_csv(csv_path, xlsx_path):
    try:
        df = pd.read_csv(csv_path, encoding="GB2312")
    except UnicodeDecodeError:
        df = pd.read_csv(csv_path, encoding="gbk")
    df.columns = [c.strip() for c in df.columns]
    orig_cols = df.columns.tolist()
    k_series = df.iloc[:, 10] if df.shape[1] > 10 else pd.Series([""] * len(df))
    a_series = df.iloc[:, 0] if df.shape[1] > 0 else pd.Series([np.nan] * len(df))
    b_series = df.iloc[:, 1] if df.shape[1] > 1 else pd.Series([np.nan] * len(df))
    df["_k_part0"] = k_series.apply(k_first_token)
    df["_a_sort"] = a_series.apply(a_sort_value)
    df["_k_num_2nd"] = k_series.apply(lambda x: extract_num_after_underscore(x, 2))
    df["_b_sort"] = b_series.apply(b_sort_value)
    df["_k_num_4th"] = k_series.apply(lambda x: extract_num_after_underscore(x, 4))
    df["_k_natural"] = k_series.apply(natural_key_str)
    df = df.sort_values(
        by=["_k_part0", "_a_sort", "_k_num_2nd", "_b_sort", "_k_num_4th", "_k_natural"],
        ascending=[True] * 6,
        na_position="last",
    ).reset_index(drop=True)
    df = df[orig_cols]
    wb = Workbook()
    ws = wb.active
    ws.title = "数据与图片"
    base_font = Font(name="DengXian", size=11)
    center_align = Alignment(horizontal="center", vertical="center")
    thin_border = Border(
        left=Side(style="thin"),
        right=Side(style="thin"),
        top=Side(style="thin"),
        bottom=Side(style="thin"),
    )
    red_fill_soft = PatternFill(fill_type="solid", fgColor="FAC9CE")
    red_fill_strong = PatternFill(fill_type="solid", fgColor="FA6666")
    stats_font = Font(name="DengXian", size=11, bold=True)
    ws.append(list(df.columns))
    for cell in ws[1]:
        cell.font = base_font
        cell.alignment = center_align
        cell.border = thin_border
    ej_columns = list(range(5, 11))
    lr_columns = list(range(12, 19))
    all_stats_cols = ej_columns + lr_columns
    column_values = {col: [] for col in all_stats_cols}
    column_compliance = {col: {"total": 0, "compliant": 0} for col in ej_columns}
    column_severe = {col: 0 for col in ej_columns}
    a_display_values = []
    k_values = []
    for _, row in df.iterrows():
        row_out = list(row)
        if len(row_out) >= 1:
            row_out[0] = a_output_value(row_out[0])
        excel_row = ws.max_row + 1
        ws.append(row_out)
        a_display_values.append(row_out[0] if row_out else None)
        k_values.append(row_out[10] if len(row_out) >= 11 else None)
        try:
            delta_areq = abs(float(row.iloc[3]) - float(row.iloc[2]))
        except (ValueError, IndexError):
            delta_areq = 0.0
        k_col_value = str(row.iloc[10]) if len(row) > 10 else ""
        for col_idx, cell_val in enumerate(row, 1):
            cell = ws.cell(row=excel_row, column=col_idx)
            cell.font = base_font
            cell.alignment = center_align
            cell.border = thin_border
            if col_idx in all_stats_cols:
                try:
                    column_values[col_idx].append(float(cell_val))
                except (ValueError, TypeError):
                    pass
            if col_idx not in ej_columns:
                continue
            try:
                slope = float(row.iloc[1]) if len(row) > 1 else 0.0
            except Exception:
                slope = 0.0
            fn_upper = os.path.basename(csv_path).upper()
            thresholds = {}
            if "TRQ" in fn_upper:
                ot = max(200, 0.1 * delta_areq)
                thresholds = {5: 100, 6: 120, 7: 0.2 * slope, 8: ot, 9: 250, 10: ot / 2}
            elif "AX" in fn_upper:
                ot = max(0.2, 0.1 * delta_areq)
                thresholds = {5: 300, 6: 350, 7: 0.2 * slope, 8: ot, 9: 800, 10: ot / 2}
            elif "EPS" in fn_upper:
                ot = max(0.2, 0.1 * delta_areq)
                if "CP" in k_col_value or "ACC" in k_col_value:
                    e_t = 80 if slope > 10 else 120 if 2 < slope <= 10 else 150
                    f_t = 100 if slope > 10 else 150 if 2 < slope <= 10 else 180
                    thresholds = {5: e_t, 6: f_t, 7: f_t, 8: ot, 9: 200, 10: ot / 2}
                else:
                    thresholds = {5: 80, 6: 120, 7: 150, 8: ot, 9: 500, 10: ot / 2}
            elif "RWS" in fn_upper:
                ot = max(0.2, 0.1 * delta_areq)
                thresholds = {5: 100, 6: 120, 7: 0.2 * slope, 8: ot, 9: 200, 10: ot / 2}
            elif "AEB" in fn_upper:
                ot = max(0.5, 0.1 * delta_areq)
                try:
                    cur_spd = float(row.iloc[0])
                except (ValueError, TypeError):
                    cur_spd = 0.0
                stl = np.interp(
                    cur_spd,
                    [10, 20, 30, 40, 50, 60, 70, 80],
                    [400, 820, 1061, 1360, 1581, 1800, 2100, 2350],
                )
                thresholds = {5: 150, 6: 200, 7: 350, 8: ot, 9: ot / 2, 10: stl}
            try:
                vcell = float(cell.value)
                column_compliance[col_idx]["total"] += 1
                is_compliant = True
                thr = thresholds.get(col_idx)
                if thr is not None:
                    av = abs(vcell)
                    if av > 1.3 * thr:
                        cell.fill = red_fill_strong
                        is_compliant = False
                        column_severe[col_idx] += 1
                    elif av > thr:
                        cell.fill = red_fill_soft
                        is_compliant = False
                if is_compliant:
                    column_compliance[col_idx]["compliant"] += 1
            except (ValueError, TypeError):
                pass
    data_start_row = 2
    for s, e in find_equal_runs(a_display_values):
        ws.merge_cells(start_row=2 + s, start_column=1, end_row=2 + e, end_column=1)
    k_runs = find_equal_runs(k_values)
    for s, e in k_runs:
        for col in (11, 2, 19):
            ws.merge_cells(
                start_row=2 + s, start_column=col, end_row=2 + e, end_column=col
            )
    image_folder = os.path.dirname(csv_path)
    image_extensions = [".png", ".jpg", ".jpeg", ".bmp"]
    margin_px = 6
    n = len(df)
    covered = set()
    for s, e in k_runs:
        covered.update(range(s, e + 1))
    single_rows = [i for i in range(n) if i not in covered]
    req_w_max = 0
    any_img = False

    def _scan_img(k_val, r1, r2):
        nonlocal any_img, req_w_max
        for ext in image_extensions:
            p = os.path.join(image_folder, f"{k_val}{ext}")
            if os.path.exists(p):
                any_img = True
                h_pt = sum(get_row_height_points(ws, r) for r in range(r1, r2 + 1))
                h_px = max(1, int(points_to_pixels(h_pt)) - margin_px)
                img = Image(p)
                w_needed = int(
                    img.width * max(0.01, h_px / float(img.height)) + margin_px
                )
                req_w_max = max(req_w_max, w_needed)
                return p
        return None

    for s, e in k_runs:
        _scan_img(k_values[s] or "", 2 + s, 2 + e)
    for i in single_rows:
        _scan_img(k_values[i] or "", 2 + i, 2 + i)
    ws.column_dimensions[get_column_letter(19)].width = (
        pixels_to_col_width(max(req_w_max, 120)) if any_img else 20
    )
    for s, e in k_runs:
        kv = k_values[s]
        if kv:
            for ext in image_extensions:
                p = os.path.join(image_folder, f"{kv}{ext}")
                if os.path.exists(p):
                    insert_img_fit_merged(ws, 2 + s, 2 + e, 19, p, margin_px)
                    break
    for i in single_rows:
        kv = k_values[i]
        if kv:
            for ext in image_extensions:
                p = os.path.join(image_folder, f"{kv}{ext}")
                if os.path.exists(p):
                    insert_img_fit_single(ws, 2 + i, 19, p, margin_px)
                    break
    ws.append([""] * len(df.columns))
    comp_row = [""] * len(df.columns)
    comp_row[0] = "达标率(%)"
    for col in ej_columns:
        tot = column_compliance[col]["total"]
        if tot > 0:
            comp_row[col - 1] = f"{column_compliance[col]['compliant']/tot*100:.2f}%"
    ws.append(comp_row)
    sev_row = [""] * len(df.columns)
    sev_row[0] = "严重不达标率(%)"
    for col in ej_columns:
        tot = column_compliance[col]["total"]
        if tot > 0:
            sev_row[col - 1] = f"{column_severe[col]/tot*100:.2f}%"
    ws.append(sev_row)
    stat_names = ["最小值", "最大值", "平均值", "中位数", "90%分位值"]
    for header in stat_names:
        r = [""] * len(df.columns)
        r[0] = header
        ws.append(r)
    for idx_s, st in enumerate(stat_names, 1):
        stat_row = len(df) + 4 + idx_s
        for col in all_stats_cols:
            vals = column_values[col]
            if vals:
                val = {
                    "最小值": np.min,
                    "最大值": np.max,
                    "平均值": np.mean,
                    "中位数": np.median,
                    "90%分位值": lambda v: np.percentile(v, 90),
                }[st](vals)
                ws.cell(row=stat_row, column=col).value = round(val, 2)
    for r in range(len(df) + 3, ws.max_row + 1):
        for c in range(1, len(df.columns) + 1):
            cell = ws.cell(row=r, column=c)
            cell.font = stats_font
            cell.alignment = center_align
            cell.border = thin_border
    for c in range(1, len(df.columns) + 1):
        col_letter = get_column_letter(c)
        max_len = max(
            (len(str(cell.value)) for cell in ws[col_letter] if cell.value is not None),
            default=0,
        )
        ws.column_dimensions[col_letter].width = max(8, min(max_len + 2, 30))
    for ci in range(12, 18):
        ws.column_dimensions[get_column_letter(ci)].hidden = True
    add_radar_report(df, wb, Path(csv_path).resolve().parent)
    wb.save(xlsx_path)
    print(f"\n=== 处理完成！生成XLSX文件：{os.path.basename(xlsx_path)} ===")


def EPSauto(blfname, dbcname, EssT, outputdata):
    print(blfname)
    is_apa = "APA" in blfname
    bn = blfname.split("_")
    os.system("BLFread .\\Log\\" + blfname + " " + dbcname + " 11d 270 601 174")
    colm_id_actual = [0, 2, 1]
    raw_data = signal_reader(colm_id_actual, "0x174")
    mask = raw_data[:, 2] == 1
    data_actu = raw_data[mask][:, :2]
    colm_id_cmd_apa = [0, 1, 2, 10]
    colm_id_cmd_cp = [0, 1, 2, 5]
    if "APA" in blfname:
        target_speeds = np.array([0, 5, 10])
        data_cmd = signal_reader(colm_id_cmd_apa, "0x270", 1)
    else:
        if "CP" in blfname:
            target_speeds = np.array([0, 10, 20, 40, 60, 80, 100, 120, 130])
            data_cmd = signal_reader(colm_id_cmd_cp, "0x11d", 1)
        else:
            if "ESS" in blfname:
                target_speeds = np.array([30, 40, 50, 60, 70, 80, 90, 100, 120])
                data_cmd = signal_reader([0, 8], "0x11d", 1)
            else:
                data_cmd = signal_reader(colm_id_cmd_cp, "0x11D", 1)
    data_cmd_new = np.empty((len(data_cmd), 3))
    for i in range(len(data_cmd)):
        data_cmd_new[i, 0] = data_cmd[i, 0]
        data_cmd_new[i, 1] = data_cmd[i, 2]
        data_cmd_new[i, 2] = data_cmd[i, 3]
    data_cmd = data_cmd_new
    colm_id_vspd = [0, 2]
    Vspd = signal_reader(colm_id_vspd, "0x601", 1)
    data_cmd = sig_trim_f(data_cmd, 2, 4)
    Data_Plot(
        blfname,
        data_cmd[:, 0],
        data_cmd[:, 1],
        data_actu[:, 0],
        data_actu[:, 1],
        Vspd[:, 0],
        Vspd[:, 1],
    )
    ID_corner = data_segment(data_cmd[:, 1])
    ID_corner = ID_corner[(-6):]
    if len(ID_corner) < 2:
        raise IndexError("测试数据异常！！！拐点不足")
    else:
        ID_corner.append(len(data_cmd) - 1)
        print(ID_corner)
        kk = 0
        for i in range(len(ID_corner) // 2):
            EssT = 0.3
            res = TrapezoidWave(
                data_cmd,
                data_actu,
                ID_corner[i * 2],
                ID_corner[i * 2 + 1] + 1,
                ID_corner[i * 2 + 2],
                Tdl_threshold=0.004,
                Ess_threshold=EssT,
                kk=kk,
            )
            actual_speed = float(bn[3][:(-3)])
            SPD = target_speeds[np.argmin(np.abs(target_speeds - actual_speed))]
            raw_data = [SPD] + [bn[2][:]] + res + [blfname]
            slope = float(re.findall("-?\\d+\\.?\\d*", str(raw_data[1]))[0])
            Tdl = float(re.findall("-?\\d+\\.?\\d*", str(raw_data[4]))[0])
            Td_fol = raw_data[5]
            ess_fol = raw_data[6]
            overshoot = raw_data[7]
            Ts = raw_data[8]
            ess_thr = raw_data[9]
            scores = [
                calculate_score(
                    "EPS", "Tdl", slope, Tdl, subtype="Small", is_apa=is_apa
                ),
                calculate_score(
                    "EPS", "Td_fol", slope, Td_fol, subtype="Small", is_apa=is_apa
                ),
                calculate_score("EPS", "ess_fol", slope, ess_fol, subtype="Small"),
                calculate_score("EPS", "overshoot", overshoot, slope, subtype="Small"),
                calculate_score(
                    "EPS", "ess_thr", ess_thr, subtype="Small", is_apa=is_apa
                ),
                calculate_score("EPS", "Ts", Ts, subtype="Small", is_apa=is_apa),
            ]
            weights = [0.35, 0.2, 0.05, 0.1, 0.1, 0.2]
            overall_score = sum((w * s for w, s in zip(weights, scores)))
            outputdata.append(raw_data + scores + [round(overall_score, 1)])
        os.system("del ID_*.txt")
