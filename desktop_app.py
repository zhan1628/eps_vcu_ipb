"""Local desktop launcher; processing runs in a cancellable child process."""

import contextlib
import json
import html
import os
from pathlib import Path
import subprocess
import sys
import traceback
from datetime import datetime

MODES = {
    "legacy": "EPS 原有动作分析（含雷达图）",
    "continuous": "EPS 连续跟随分析",
    "longitudinal": "VCU / IPB 规则分析",
    "vcu": "VCU 规则分析",
    "ipb": "IPB 规则分析",
}


def selected_modes(selected, eps_kind="原有动作 + 连续跟随"):
    result=[]
    if selected.get("eps"):
        result += {"原有动作 + 连续跟随":["legacy","continuous"], "连续跟随":["continuous"], "原有动作（含雷达图）":["legacy"]}[eps_kind]
    result += [m for m in ("vcu","ipb") if selected.get(m)]
    return result


def save_json(path, data):
    path = Path(path)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)


def worker(job_path):
    job = json.loads(Path(job_path).read_text(encoding="utf-8"))
    out = Path(job["output"])
    failures = []
    with (out / "运行日志.txt").open(
        "w", encoding="utf-8", buffering=1
    ) as log, contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
        try:
            from run_recovered import main

            for stage, mode in enumerate(job["modes"], 1):

                def progress(index, total, name):
                    save_json(
                        out / "progress.json",
                        {
                            "stage": stage,
                            "stages": len(job["modes"]),
                            "mode": mode,
                            "index": index,
                            "total": total,
                            "name": name,
                        },
                    )

                args = [
                    "--data",
                    job["base"],
                    "--output",
                    str(out / mode),
                    "--mode",
                    mode,
                    "--dbc",
                    job["dbc"],
                    "--logs",
                    *job["logs"],
                ]
                if job.get("rules"):
                    args += ["--rules", job["rules"]]
                try:
                    main(args, progress=progress)
                except Exception as exc:
                    failures.append({"mode": mode, "error": str(exc)})
                    traceback.print_exc()
        except Exception as exc:
            failures.append({"mode": "startup", "error": str(exc)})
            traceback.print_exc()
        links = []
        for path in sorted(out.rglob("*")):
            if path.is_file() and path.suffix.lower() in (
                ".html",
                ".xlsx",
                ".png",
                ".csv",
            ):
                relative = path.relative_to(out).as_posix()
                links.append(
                    '<li><a href="'
                    + html.escape(relative, quote=True)
                    + '">'
                    + html.escape(relative)
                    + "</a></li>"
                )
        title = "部分分析失败" if failures else "分析完成"
        report = out / "report.html"
        report.write_text(
            '<!doctype html><meta charset="utf-8"><title>分析结果</title><style>body{font-family:system-ui;max-width:1000px;margin:40px auto;padding:20px;line-height:1.8}a{color:#1669ad}</style><h1>'
            + title
            + "</h1><p>运行完成不代表指标通过。请查看各报告的有效区间、未覆盖项及测量结果。</p><p>"
            + html.escape("；".join(x["error"] for x in failures))
            + "</p><ul>"
            + "".join(links)
            + "</ul>",
            encoding="utf-8",
        )
        from unified_report import build_report
        build_report(out, report, failures)
        summary = {
            "failures": failures,
            "reports": [str(report)],
            "status": "partial_failure" if failures else "completed",
        }
        save_json(out / "completion.json", summary)
    return 1 if failures else 0


def open_path(path):
    path = str(Path(path).resolve())
    if sys.platform == "win32":
        os.startfile(path)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


def launch_gui(base):
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox
    from gui_inputs import resolve_inputs

    base = Path(base).resolve()
    root = tk.Tk()
    root.title("泊车执行器性能分析平台")
    root.geometry(f"{min(960, root.winfo_screenwidth() - 80)}x{min(800, root.winfo_screenheight() - 100)}")
    root.minsize(640, 420)
    style = ttk.Style(root)
    if "clam" in style.theme_names():
        style.theme_use("clam")
    style.configure("TFrame", background="#f4f6fa")
    style.configure("TLabel", background="#f4f6fa", font=("Arial", 11))
    style.configure("Title.TLabel", font=("Arial", 21, "bold"), foreground="#18334e")
    style.configure("TButton", padding=(12, 7))
    style.configure("TLabelframe", background="#f4f6fa")
    style.configure(
        "TLabelframe.Label", font=("Arial", 12, "bold"), background="#f4f6fa"
    )
    # Reserve the footer before allocating the scrollable content area.
    footer = ttk.Frame(root, padding=(16, 8, 16, 12))
    footer.pack(side="bottom", fill="x")
    body = ttk.Frame(root)
    body.pack(fill="both", expand=True)
    canvas = tk.Canvas(body, background="#f4f6fa", highlightthickness=0)
    scrollbar = ttk.Scrollbar(body, orient="vertical", command=canvas.yview)
    scrollbar.pack(side="right", fill="y")
    canvas.pack(side="left", fill="both", expand=True)
    canvas.configure(yscrollcommand=scrollbar.set)
    frame = ttk.Frame(canvas, padding=20)
    content_window = canvas.create_window((0, 0), window=frame, anchor="nw")
    frame.bind("<Configure>", lambda event: canvas.configure(scrollregion=canvas.bbox("all")))
    canvas.bind("<Configure>", lambda event: canvas.itemconfigure(content_window, width=event.width))

    def scroll_body(event):
        if canvas.winfo_exists() and frame.winfo_height() > canvas.winfo_height():
            step = -1 if event.delta > 0 or getattr(event, "num", None) == 4 else 1
            canvas.yview_scroll(step * 3, "units")

    root.bind("<MouseWheel>", scroll_body, add="+")
    root.bind("<Button-4>", scroll_body, add="+")
    root.bind("<Button-5>", scroll_body, add="+")
    ttk.Label(frame, text="泊车执行器性能分析平台", style="Title.TLabel").pack(
        anchor="w"
    )
    ttk.Label(
        frame, text="选好数据，一键分析。未选择的数据项自动使用原来的默认目录。"
    ).pack(anchor="w", pady=(8, 16))
    selected = []
    dbc = tk.StringVar()
    output = tk.StringVar(value=str(base / "results"))
    log_label = tk.StringVar(value="未选择 · 默认读取 log / Log 文件夹")
    status = tk.StringVar(value="准备就绪")
    detail = tk.StringVar(value="默认与旧版一致：EPS 原有分析 + 连续分析。")
    process = None
    run_dir = None
    handle = None
    cancelled = False
    controls = []
    report_paths = []
    box = ttk.LabelFrame(frame, text="1  数据文件", padding=14)
    box.pack(fill="x", pady=6)

    def choose_logs(folder=False):
        nonlocal selected
        if folder:
            path = filedialog.askdirectory(parent=root, title="选择日志文件夹")
            if not path:
                return
            selected = sorted(
                str(p)
                for p in Path(path).iterdir()
                if p.is_file() and p.suffix.lower() == ".blf"
            )
            if not selected:
                messagebox.showwarning(
                    "没有日志",
                    "此文件夹没有 BLF 文件；将继续使用默认日志目录。",
                    parent=root,
                )
        else:
            paths = filedialog.askopenfilenames(
                parent=root,
                title="选择 BLF 日志（可多选）",
                filetypes=[("BLF 日志", "*.blf *.BLF")],
            )
            if not paths:
                return
            selected = list(paths)
        log_label.set(
            f"已选择 {len(selected)} 个日志"
            + (" · " + Path(selected[0]).name if selected else "")
            if selected
            else "未选择 · 默认读取 log / Log 文件夹"
        )

    row = ttk.Frame(box)
    row.pack(fill="x")
    for title, command in [
        ("选择日志", lambda: choose_logs()),
        ("选择日志文件夹", lambda: choose_logs(True)),
    ]:
        b = ttk.Button(row, text=title, command=command)
        b.pack(side="left", padx=(0, 8))
        controls.append(b)
    ttk.Label(box, textvariable=log_label, wraplength=770).pack(anchor="w", pady=8)

    def choose_dbc():
        path = filedialog.askopenfilename(
            parent=root,
            title="选择匹配日志的 DBC",
            filetypes=[("DBC 文件", "*.dbc *.DBC")],
        )
        if path:
            dbc.set(path)

    row = ttk.Frame(box)
    row.pack(fill="x")
    b = ttk.Button(row, text="选择 DBC", command=choose_dbc)
    b.pack(side="left", padx=(0, 8))
    controls.append(b)
    entry = ttk.Entry(row, textvariable=dbc)
    entry.pack(side="left", fill="x", expand=True)
    controls.append(entry)
    ttk.Label(
        box, text="DBC 留空：自动使用默认目录中唯一的 DBC 文件。", foreground="#566579"
    ).pack(anchor="w", pady=(7, 0))

    def reset():
        nonlocal selected
        selected = []
        dbc.set("")
        log_label.set("未选择 · 默认读取 log / Log 文件夹")

    b = ttk.Button(box, text="恢复默认输入", command=reset)
    b.pack(anchor="e", pady=(8, 0))
    controls.append(b)
    ttk.Label(
        box, text="默认目录：" + str(base), wraplength=770, foreground="#566579"
    ).pack(anchor="w", pady=(4, 0))
    modules = ttk.LabelFrame(frame, text="2  分析内容", padding=14)
    modules.pack(fill="x", pady=6)
    modes = {m: tk.BooleanVar(value=m == "eps") for m in ("eps", "vcu", "ipb")}
    for m, label in [("eps", "EPS 转向分析"), ("vcu", "VCU 驱动分析"), ("ipb", "IPB 制动分析")]:
        b = ttk.Checkbutton(modules, text=label, variable=modes[m])
        b.pack(anchor="w", pady=3)
        controls.append(b)
    eps_kind = tk.StringVar(value="原有动作 + 连续跟随")
    ttk.Label(modules, text="EPS 分析方式：").pack(anchor="w", pady=(6, 0))
    eps_choice = ttk.Combobox(modules, textvariable=eps_kind, state="readonly",
        values=["原有动作 + 连续跟随", "连续跟随", "原有动作（含雷达图）"])
    eps_choice.pack(anchor="w")
    controls.append(eps_choice)
    ttk.Label(
        modules,
        text="真实连续泊车日志建议选择“EPS 连续跟随分析”。VCU/IPB 结果仍需实车验证。",
        foreground="#566579",
        wraplength=770,
    ).pack(anchor="w", pady=(8, 0))
    dest = ttk.Frame(frame)
    dest.pack(fill="x", pady=10)
    ttk.Label(dest, text="结果位置：").pack(side="left")
    entry = ttk.Entry(dest, textvariable=output)
    entry.pack(side="left", fill="x", expand=True, padx=8)
    controls.append(entry)

    def choose_output():
        p = filedialog.askdirectory(parent=root, title="选择结果保存位置")
        if p:
            output.set(p)

    b = ttk.Button(dest, text="更改", command=choose_output)
    b.pack(side="left")
    controls.append(b)
    progressbar = ttk.Progressbar(footer, mode="determinate", maximum=100)
    progressbar.pack(fill="x", pady=(10, 8))
    ttk.Label(footer, textvariable=status, font=("Arial", 12, "bold")).pack(anchor="w")
    detail_label = ttk.Label(footer, textvariable=detail, wraplength=580)
    detail_label.pack(anchor="w", pady=(6, 10))
    footer.bind("<Configure>", lambda event: detail_label.configure(wraplength=max(200, event.width - 40)))
    actions = ttk.Frame(footer)
    actions.pack(fill="x", side="bottom", pady=(8, 0))

    def enable(enabled):
        for c in controls:
            c.configure(state=("readonly" if c is eps_choice else "normal") if enabled else "disabled")
        start.configure(state="normal" if enabled else "disabled")
        cancel.configure(state="disabled" if enabled else "normal")

    def start_run():
        nonlocal process, run_dir, handle, cancelled, report_paths
        try:
            chosen, files = resolve_inputs(
                base, dbc.get().strip() or None, selected or None
            )
            chosen_modes = selected_modes({m:v.get() for m,v in modes.items()}, eps_kind.get())
            if not chosen_modes:
                raise ValueError("请至少选择一种分析内容。")
            if not output.get().strip():
                raise ValueError("请选择结果保存位置。")
            run_dir = Path(
                output.get()
            ).expanduser().resolve() / datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            run_dir.mkdir(parents=True)
            job = {
                "base": str(base),
                "output": str(run_dir),
                "dbc": str(chosen),
                "logs": [str(p) for p in files],
                "modes": chosen_modes,
            }
            if (base / "longitudinal_rules.json").is_file():
                job["rules"] = str(base / "longitudinal_rules.json")
            save_json(run_dir / "job.json", job)
            command = (
                [sys.executable, "--worker", str(run_dir / "job.json")]
                if getattr(sys, "frozen", False)
                else [
                    sys.executable,
                    str(Path(__file__).with_name("launch_windows.py")),
                    "--worker",
                    str(run_dir / "job.json"),
                ]
            )
            handle = (run_dir / "启动日志.txt").open("w", encoding="utf-8")
            options = (
                {"creationflags": subprocess.CREATE_NO_WINDOW}
                if sys.platform == "win32"
                else {}
            )
            process = subprocess.Popen(command, stdout=handle, stderr=handle, **options)
        except Exception as exc:
            if handle:
                handle.close()
                handle = None
            messagebox.showerror("无法开始分析", str(exc), parent=root)
            return
        cancelled = False
        report_paths = []
        enable(False)
        view.configure(state="disabled")
        folder_button.configure(state="normal")
        progressbar["value"] = 0
        status.set("正在准备分析…")
        detail.set(f"{len(files)} 个日志 · DBC：{chosen.name}")
        root.after(200, poll)

    def poll():
        nonlocal process, handle, report_paths
        if process is None:
            return
        try:
            p = json.loads((run_dir / "progress.json").read_text(encoding="utf-8"))
            progressbar["value"] = (
                100
                * ((p["stage"] - 1) + (p["index"] - 1) / max(1, p["total"]))
                / p["stages"]
            )
            status.set(f"{MODES[p['mode']]} · 正在分析 {p['index']}/{p['total']}")
            detail.set(p["name"])
        except (OSError, ValueError, KeyError):
            pass
        code = process.poll()
        if code is None:
            root.after(300, poll)
            return
        process = None
        if handle:
            handle.close()
            handle = None
        enable(True)
        if cancelled:
            status.set("已取消")
            detail.set("本次结果不完整，请勿用于评价。输出文件夹内已保留日志。")
            save_json(run_dir / "cancelled.json", {"cancelled": True})
            return
        try:
            result = json.loads(
                (run_dir / "completion.json").read_text(encoding="utf-8")
            )
        except (OSError, ValueError):
            result = {
                "failures": [
                    {
                        "mode": "startup",
                        "error": "分析进程未正常结束，请查看启动日志和运行日志。",
                    }
                ],
                "reports": [],
            }
        report_paths = result.get("reports", [])
        view.configure(state="normal" if report_paths else "disabled")
        if result["failures"] or code:
            status.set("部分分析失败，请查看诊断信息")
            detail.set("；".join(x["error"] for x in result["failures"])[:350])
        else:
            progressbar["value"] = 100
            status.set("分析完成")
            detail.set(
                "完成不代表指标通过。请查看报告中的有效区间、未覆盖项及测量结果。"
            )

    def cancel_run():
        nonlocal cancelled
        if process and process.poll() is None:
            cancelled = True
            process.terminate()
            status.set("正在取消…")
            cancel.configure(state="disabled")

    def show_reports():
        if len(report_paths) == 1:
            open_path(report_paths[0])
        elif report_paths:
            win = tk.Toplevel(root)
            win.title("选择报告")
            for p in report_paths:
                ttk.Button(
                    win,
                    text=str(Path(p).relative_to(run_dir)),
                    command=lambda x=p: open_path(x),
                ).pack(fill="x", padx=18, pady=8)

    def copy_diagnostics():
        text = status.get() + "\n" + detail.get()
        if run_dir:
            text += "\n输出目录：" + str(run_dir)
            for name in ["启动日志.txt", "运行日志.txt"]:
                try:
                    text += (
                        "\n"
                        + name
                        + "\n"
                        + (run_dir / name).read_text(
                            encoding="utf-8", errors="replace"
                        )[-12000:]
                    )
                except OSError:
                    pass
        root.clipboard_clear()
        root.clipboard_append(text)
        messagebox.showinfo("已复制", "诊断信息已复制，可粘贴给维护人员。", parent=root)

    start = ttk.Button(actions, text="开始分析", command=start_run)
    start.grid(row=0, column=0, sticky="ew", padx=(0, 8), pady=4)
    cancel = ttk.Button(actions, text="取消", command=cancel_run, state="disabled")
    cancel.grid(row=0, column=1, sticky="ew", padx=(0, 8), pady=4)
    view = ttk.Button(actions, text="查看报告", command=show_reports, state="disabled")
    view.grid(row=0, column=2, sticky="ew", pady=4)
    folder_button = ttk.Button(
        actions,
        text="打开结果文件夹",
        command=lambda: open_path(run_dir),
        state="disabled",
    )
    folder_button.grid(row=1, column=0, sticky="ew", padx=(0, 8), pady=4)
    ttk.Button(actions, text="复制诊断信息", command=copy_diagnostics).grid(
        row=1, column=1, columnspan=2, sticky="ew", pady=4
    )
    for column in range(3):
        actions.columnconfigure(column, weight=1)

    def close():
        if process and process.poll() is None:
            if not messagebox.askyesno(
                "分析正在运行", "关闭窗口将取消本次分析，是否关闭？", parent=root
            ):
                return
            cancel_run()
            process.wait(timeout=10)
            if run_dir:
                save_json(run_dir / "cancelled.json", {"cancelled": True})
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", close)
    root.mainloop()
    return 0
