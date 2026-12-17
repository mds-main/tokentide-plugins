#!/usr/bin/env python3
"""Crop sub-regions (video thumbnails, buyer portraits, logos) from uploaded flat mockups using FFmpeg.

Plan JSON schema:
{
  "crops": [
    {
      "name": "hero_interview",
      "source": "assets/mockups/slide04.jpg",
      "box": [0.52, 0.31, 0.41, 0.40],   // normalized [x, y, w, h] in 0..1
      "out": "assets/crops/hero_interview.png",
      "scale": "1280:-2"                  // optional FFmpeg scale expression
    }
  ]
}
"""
from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

import common


def main():
    p = argparse.ArgumentParser(description="Extract sharp crops from uploaded mockups")
    p.add_argument("--project", required=True, help="Project root folder")
    p.add_argument("--plan", required=True, help="JSON plan listing crops")
    a = p.parse_args()

    root = Path(a.project).resolve()
    plan = json.loads(Path(a.plan).read_text(encoding="utf-8"))
    ff = common.require_ffmpeg()

    for item in plan.get("crops", []):
        src = root / item["source"] if not Path(item["source"]).is_absolute() else Path(item["source"])
        out = root / item["out"] if not Path(item["out"]).is_absolute() else Path(item["out"])
        out.parent.mkdir(parents=True, exist_ok=True)
        x, y, w, h = item["box"]
        vf = f"crop=iw*{w:.6f}:ih*{h:.6f}:iw*{x:.6f}:ih*{y:.6f}"
        if item.get("scale"):
            vf += f",scale={item['scale']}:flags=lanczos"
        cmd = [ff, "-y", "-i", str(src), "-vf", vf, "-frames:v", "1", str(out)]
        subprocess.run(cmd, check=True, capture_output=True)
        print(f"[crop] {item['name']} -> {out}")


if __name__ == "__main__":
    main()
