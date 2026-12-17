#!/usr/bin/env python3
"""Scaffold a new Tokentide Motion Graphics Studio project (Remotion 4 + asset folders + project.json)."""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
TEMPLATE_DIR = SKILL_DIR / "templates" / "remotion"

CANVASES = {
    "16:9": (1920, 1080),
    "9:16": (1080, 1920),
    "1:1": (1080, 1080),
}


def slugify(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "motion-project"


def main():
    p = argparse.ArgumentParser(description="Initialize a Motion Graphics Studio project")
    p.add_argument("title", help="Project title")
    p.add_argument("--dir", help="Target project directory (default: projects/<slug>)")
    p.add_argument("--canvas", choices=list(CANVASES), default="16:9")
    p.add_argument("--fps", type=int, default=60)
    p.add_argument("--tier", choices=("pro", "max"), default="pro")
    p.add_argument("--install", action="store_true", help="Run npm install inside remotion/")
    a = p.parse_args()

    root = Path(a.dir).resolve() if a.dir else (Path.cwd() / "projects" / slugify(a.title)).resolve()
    width, height = CANVASES[a.canvas]

    for sub in (
        "assets/mockups",
        "assets/crops",
        "assets/images",
        "assets/cutouts",
        "assets/videos",
        "assets/audio",
        "renders/audio_stems",
        "qa",
        "logs",
    ):
        (root / sub).mkdir(parents=True, exist_ok=True)

    rem_dst = root / "remotion"
    if not rem_dst.exists():
        shutil.copytree(TEMPLATE_DIR, rem_dst)
    (rem_dst / "public" / "assets").mkdir(parents=True, exist_ok=True)

    models = {
        "pro": {
            "image": "muse-image-2",
            "edit": "muse-image-2-edit",
            "video": "kling-v4-5-preview-image-to-video",
            "t2v": "kling-v4-5-preview-text-to-video",
            "hero_video": "kling-v4-5-preview-image-to-video",
            "hero_resolution": "1080p",
            "card_resolution": "480p",
            "music": "lyria-3-pro",
            "sfx": "elevenlabs-sound-effects-v2",
        },
        "max": {
            "image": "muse-image-2",
            "edit": "muse-image-2-edit",
            "video": "kling-v4-5-preview-image-to-video",
            "t2v": "kling-v4-5-preview-text-to-video",
            "hero_video": "kling-v4-5-preview-image-to-video",
            "hero_resolution": "1080p",
            "card_resolution": "1080p",
            "music": "lyria-3-pro",
            "sfx": "elevenlabs-sound-effects-v2",
        },
    }[a.tier]

    meta = {
        "title": a.title,
        "slug": slugify(a.title),
        "canvas": a.canvas,
        "width": width,
        "height": height,
        "fps": a.fps,
        "tier": a.tier,
        "models": models,
    }
    (root / "project.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

    if a.install:
        print(f"[init] Installing Remotion dependencies in {rem_dst}...")
        subprocess.run(["npm", "install"], cwd=str(rem_dst), check=True)

    print(f"[OK] Project ready at {root}")
    print(f"     Canvas: {a.canvas} ({width}x{height} @ {a.fps} fps) · Tier: {a.tier}")
    print(f"     Default models: images={models['image']}/{models['edit']}, videos={models['video']} (hero={models['hero_resolution']}, cards={models['card_resolution']})")


if __name__ == "__main__":
    main()
