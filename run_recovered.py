"""Run the recovered, readable EPS source with portable BLF/DBC decoding.
Default mode imports EPS_source.py and does not execute the original bytecode.
Use --reference with Python 3.13 for a comparison against EPS.original.pyc.
"""

import argparse
import csv
import dis
import marshal
import os
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import can
import cantools
import numpy as np

HEADERS = [
    "车速",
    "角速度",
    "起始角度",
    "目标角度",
    "响应延迟",
    "跟随延迟",
    "跟随延迟最大值",
    "超调量",
    "调整时间",
    "稳态误差",
    "filename",
    "Tdl得分",
    "Td_fol得分",
    "ess_fol得分",
    "overshoot得分",
    "ess_thr得分",
    "Ts得分",
    "综合得分",
]


def load_original_functions():
    if sys.version_info[:2] != (3, 13):
        raise RuntimeError("Original bytecode requires Python 3.13")
    home = Path(__file__).resolve().parent
    code = marshal.loads((home / "EPS.original.pyc").read_bytes()[16:])
    # Keep imports and all original definitions; exclude the original batch entry point.
    cut = next(i.offset for i in dis.get_instructions(code) if i.line_number == 817)
    none_index = next(i for i, v in enumerate(code.co_consts) if v is None)
    code = code.replace(
        co_code=code.co_code[:cut] + bytes([dis.opmap["RETURN_CONST"], none_index]),
        co_exceptiontable=b"",
    )
    namespace = {"__file__": str(home / "EPS.py"), "__name__": "eps_reference"}
    previous = Path.cwd()
    try:
        exec(code, namespace)
    finally:
        os.chdir(previous)
    return namespace


class Decoder:
    def __init__(self, dbc):
        self.db = cantools.database.load_file(
            str(dbc), encoding="gb18030", strict=False, sort_signals=None
        )
        self.rows = {}

    def load(self, path):
        rows = defaultdict(list)
        with can.BLFReader(path) as reader:
            # Preserve relative timestamps without adding/subtracting Unix epoch floats.
            reader.start_timestamp = 0
            for frame in reader:
                if frame.arbitration_id not in (0x174, 0x270, 0x11D, 0x601):
                    continue
                message = self.db.get_message_by_frame_id(frame.arbitration_id)
                decoded = message.decode(frame.data, decode_choices=False)
                rows[frame.arbitration_id].append(
                    [round(frame.timestamp, 6), frame.channel + 1]
                    + [round(decoded[signal.name], 6) for signal in message.signals]
                )
        self.rows = {key: np.asarray(value) for key, value in rows.items()}

    def signal_reader(self, column, ID, Chn=None):
        values = self.rows[int(ID, 16)]
        if Chn is None:
            if len(values) < 2:
                raise ValueError(
                    "Original channel-selection logic requires at least two frames"
                )
            ch1, ch2 = values[0, 1], values[1, 1]
            Chn = (
                ch1
                if ch1 == ch2
                else ch2 if values[1, 0] - values[0, 0] > 0.005 else ch1
            )
        return values[values[:, 1] == Chn][:, column]


class OSAdapter:
    def __getattr__(self, name):
        return getattr(os, name)

    def system(self, command):
        # Decoding is performed by Decoder.load before EPSauto; no scratch TXT files are needed.
        if command.startswith("BLFread ") or command == "del ID_*.txt":
            return 0
        raise RuntimeError(f"Unexpected original command: {command}")


def main(argv=None, progress=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--reference",
        action="store_true",
        help="Use original Python 3.13 bytecode for comparison",
    )
    parser.add_argument(
        "--data", type=Path, required=True, help="Original dist_V1 directory"
    )
    parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="Separate destination for generated files",
    )
    parser.add_argument(
        "--mode",
        choices=["legacy", "continuous", "both", "longitudinal", "vcu", "ipb"],
        default="both",
    )
    parser.add_argument(
        "--channel",
        type=int,
        default=1,
        help="Continuous analysis CAN channel (one-based)",
    )
    parser.add_argument(
        "--rules", type=Path, help="Optional longitudinal rule configuration JSON"
    )
    parser.add_argument(
        "--dbc", type=Path, help="Explicit DBC; otherwise use data directory"
    )
    parser.add_argument(
        "--logs", type=Path, nargs="+", help="Explicit BLF files; otherwise use log/Log"
    )
    args = parser.parse_args(argv)
    source, destination = args.data.resolve(), args.output.resolve()
    destination.mkdir(parents=True, exist_ok=True)
    from gui_inputs import resolve_inputs

    dbc, files = resolve_inputs(source, args.dbc, args.logs)
    candidates = [dbc]
    import EPS_source

    core = load_original_functions() if args.reference else vars(EPS_source)
    decoder = Decoder(candidates[0])
    if args.mode in ("longitudinal", "vcu", "ipb"):
        from longitudinal_analysis import run_longitudinal

        failures = run_longitudinal(
            files,
            decoder.db,
            destination / "longitudinal",
            args.channel,
            candidates[0],
            args.rules,
            progress=progress,
            subsystems=(args.mode.upper(),) if args.mode != "longitudinal" else ("VCU", "IPB"),
        )
        if failures:
            raise RuntimeError(
                "Some VCU/IPB analyses failed; see longitudinal/run_info.json"
            )
        return
    if args.mode in ("continuous", "both"):
        from continuous_analysis import run_batch

        failures = run_batch(
            files,
            decoder.db,
            destination / "continuous",
            args.channel,
            progress=progress,
        )
        if failures:
            raise RuntimeError(
                "Some continuous analyses failed; see continuous/failures.json"
            )
        if args.mode == "continuous":
            return
    core["signal_reader"] = decoder.signal_reader
    core["os"] = OSAdapter()
    core["_script_dir"] = destination
    previous = Path.cwd()
    try:
        os.chdir(destination)
        rows = [HEADERS]
        for index, path in enumerate(files, 1):
            if progress:
                progress(index, len(files), path.name)
            decoder.load(path)
            core["EPSauto"](path.name, str(candidates[0]), 0.1, rows)
        output = destination / datetime.now().strftime("EPSresult%Y%m%d%H%M%S.csv")
        with output.open("w", encoding="gb2312", newline="") as stream:
            csv.writer(stream).writerows(rows)
        core["process_csv"](
            str(output), str(output.with_name(output.stem + "_带图片.xlsx"))
        )
        print(f"Finished: {output}")
    finally:
        os.chdir(previous)


if __name__ == "__main__":
    main()
