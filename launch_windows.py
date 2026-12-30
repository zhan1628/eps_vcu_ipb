"""Windowed entry point, with a separate analysis worker for frozen Windows apps."""

import sys
from pathlib import Path


def application_directory():
    return (
        Path(sys.executable).resolve().parent
        if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parent
    )


def launch():
    if len(sys.argv) > 1 and sys.argv[1] == "--worker":
        from desktop_app import worker

        return worker(sys.argv[2])
    if len(sys.argv) > 1 and sys.argv[1] == "--self-test":
        import tkinter as tk
        import unified_report
        import desktop_app, gui_inputs, run_recovered, performance_rules, longitudinal_analysis, continuous_analysis, EPS_source

        root = tk.Tk()
        root.withdraw()
        root.update()
        root.destroy()
        if len(sys.argv) > 2:
            Path(sys.argv[2]).write_text("GUI_IMPORTS_OK", encoding="utf-8")
        return 0
    from desktop_app import launch_gui

    return launch_gui(application_directory())


if __name__ == "__main__":
    raise SystemExit(launch())
