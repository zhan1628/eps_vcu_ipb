"""Input resolution shared by the desktop UI and command-line runner."""

from pathlib import Path


def resolve_inputs(base, dbc=None, logs=None):
    base = Path(base).resolve()
    if dbc:
        chosen = Path(dbc).resolve()
        if not chosen.is_file() or chosen.suffix.lower() != ".dbc":
            raise ValueError("选择的 DBC 文件不存在或扩展名不正确。")
    else:
        candidates = sorted(
            p for p in base.iterdir() if p.is_file() and p.suffix.lower() == ".dbc"
        )
        if len(candidates) != 1:
            raise ValueError(
                "默认目录需要且只能有一个 DBC 文件；请点击“选择 DBC”指定文件。"
            )
        chosen = candidates[0]
    if logs:
        files = [Path(p).resolve() for p in logs]
    else:
        folder = base / "log"
        if not folder.is_dir():
            folder = base / "Log"
        files = (
            sorted(
                p.resolve()
                for p in folder.iterdir()
                if p.is_file() and p.suffix.lower() == ".blf"
            )
            if folder.is_dir()
            else []
        )
    files = list(dict.fromkeys(files))
    if not files:
        raise ValueError(
            "未找到 BLF 日志。请选择日志，或将日志放到默认目录的 log / Log 文件夹。"
        )
    if any(not p.is_file() or p.suffix.lower() != ".blf" for p in files):
        raise ValueError("选中的日志不存在或不是 BLF 文件。")
    if len({p.name.casefold() for p in files}) != len(files):
        raise ValueError("不同文件夹中存在同名日志，会造成报告重名。请分批分析。")
    return chosen, files
