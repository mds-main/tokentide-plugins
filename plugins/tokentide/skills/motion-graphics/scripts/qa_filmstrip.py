#!/usr/bin/env python3
"""Generate 12-frame visual QA contact sheets and run technical video/audio verification."""
from __future__ import annotations

import argparse
import re
import subprocess
from pathlib import Path

import common


def probe_video(path: Path, ff: str) -> dict:
    r = subprocess.run([ff, "-i", str(path)], capture_output=True, text=True)
    txt = r.stderr
    info = {}
    m = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", txt)
    if m:
        info["duration_s"] = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    m = re.search(r"Video:.*?,\s*(\d{3,5})x(\d{3,5}).*?([\d.]+)\s*fps", txt)
    if m:
        info["width"], info["height"], info["fps"] = int(m.group(1)), int(m.group(2)), float(m.group(3))
    return info


def measure_loudness(path: Path, ff: str) -> dict:
    r = subprocess.run(
        [ff, "-i", str(path), "-af", "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=summary", "-f", "null", "-"],
        capture_output=True, text=True,
    )
    out = {}
    for key, pat in (("integrated_lufs", r"Input Integrated:\s*([-\d.]+)"), ("true_peak_dbtp", r"Input True Peak:\s*([-\d.]+)")):
        m = re.search(pat, r.stderr)
        if m:
            out[key] = float(m.group(1))
    return out


def make_filmstrip(video: Path, out_jpg: Path, ff: str, cols: int = 4, rows: int = 3):
    info = probe_video(video, ff)
    dur = info.get("duration_s") or 10.0
    n = cols * rows
    fps_expr = f"{n / max(dur, 0.5):.4f}"
    vf = f"fps={fps_expr},scale=480:-2,tile={cols}x{rows}:margin=4:padding=4:color=0x0b1220"
    subprocess.run([ff, "-y", "-i", str(video), "-vf", vf, "-frames:v", "1", "-q:v", "2", str(out_jpg)],
                   check=True, capture_output=True)
    return info


def main():
    p = argparse.ArgumentParser(description="Build visual QA filmstrips & verify technical specs")
    p.add_argument("--project", required=True)
    a = p.parse_args()

    root = Path(a.project).resolve()
    renders = root / "renders"
    qa_dir = root / "qa"
    qa_dir.mkdir(parents=True, exist_ok=True)
    ff = common.require_ffmpeg()

    for label, fname in (("clean", "master_clean_no_text.mp4"), ("preview", "master_preview_with_text.mp4")):
        vp = renders / fname
        if not vp.exists():
            print(f"[SKIP] {fname} not found")
            continue
        sheet = qa_dir / f"{label}_filmstrip.jpg"
        info = make_filmstrip(vp, sheet, ff)
        loud = measure_loudness(vp, ff)
        print(f"[QA] {fname}: {info.get('width')}x{info.get('height')} @ {info.get('fps')} fps · {info.get('duration_s', 0):.2f}s · LUFS={loud.get('integrated_lufs')} · TP={loud.get('true_peak_dbtp')} dBTP")
        print(f"     Filmstrip -> {sheet}")


if __name__ == "__main__":
    main()
