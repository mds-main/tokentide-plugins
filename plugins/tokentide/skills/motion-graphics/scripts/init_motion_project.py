#!/usr/bin/env python3
"""Scaffold a new Tokentide Motion Graphics Studio project (Remotion 4 + asset folders + project.json)."""
from __future__ import annotations

import argparse
import json
import math
import re
import shutil
import subprocess
from pathlib import Path

import apiclient as api

SKILL_DIR = Path(__file__).resolve().parent.parent
TEMPLATE_DIR = SKILL_DIR / "templates" / "remotion"

CANVASES = {
    "16:9": (1920, 1080),
    "9:16": (1080, 1920),
    "1:1": (1080, 1080),
}

FALLBACK_MODELS = {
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
        "tts": "elevenlabs-tts-v4-turbo",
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
        "tts": "elevenlabs-tts-v4-turbo",
    },
}


def _res_px(r: str) -> float:
    low = str(r or "").lower()
    if low in ("8k", "4320p"):
        return 4320
    if low in ("4k", "2160p"):
        return 2160
    if low in ("2k", "1440p"):
        return 1440
    if low == "1k":
        return 1080
    m = re.search(r"\d+(?:\.\d+)?", low)
    return float(m.group()) if m else 0.0


def _pick_on_frontier(items: list[dict], tier: str) -> dict | None:
    """Pick Pro (middle price band) or Max (highest quality Elo) from a Pareto frontier sorted cheapest-first."""
    if not items:
        return None
    if tier == "max" or len(items) == 1:
        return items[-1]
    if len(items) == 2:
        return items[0]
    costs = [float((x.get("pricing") or {}).get("standard_unit_usd") or (x.get("pricing") or {}).get("list_unit_usd") or 0) for x in items]
    lo, hi = costs[0], costs[-1]
    if lo <= 0 or hi <= lo:
        return items[len(items) // 2]
    e2 = lo * (hi / lo) ** (2 / 3) * 1.0001
    idx = max([i for i in range(1, len(items) - 1) if costs[i] <= e2] or [1])
    return items[idx]


def resolve_pareto_models(tier: str, offline: bool = False) -> tuple[dict, str]:
    """Query Tokentide's live /v1/models/pareto across image, image_edit, video_i2v, video_t2v, music & tts,
    filtering by motion-graphics capabilities (>=1080p video, multi-ref edit). Falls back cleanly if offline."""
    models = dict(FALLBACK_MODELS[tier])
    if offline:
        return models, "fallback"
    try:
        key, _ = api.key_source()
        if not key:
            return models, "fallback"
    except Exception:
        return models, "fallback"

    def _pareto(cat: str, include_dominated: bool = False) -> list[dict]:
        try:
            qs = f"/models/pareto?category={cat}&cost_basis=standard&include_dominated={'true' if include_dominated else 'false'}"
            j = api.get(qs, retries=1).json()
            data = j.get("data") if isinstance(j, dict) else None
            return [x for x in data if isinstance(x, dict) and x.get("id")] if isinstance(data, list) else []
        except Exception:
            return []

    used_pareto = False

    imgs = [x for x in _pareto("image") if x.get("is_pareto")]
    img_pick = _pick_on_frontier(imgs, tier)
    if img_pick:
        models["image"] = img_pick["id"]
        used_pareto = True

    edits = [
        x for x in _pareto("image_edit", include_dominated=True)
        if x.get("is_pareto") and ((x.get("specs") or {}).get("max_input_images") or 2) >= 2
    ]
    if not edits:
        edits = [
            x for x in _pareto("image_edit", include_dominated=True)
            if ((x.get("specs") or {}).get("max_input_images") or 2) >= 2
        ]
    edit_pick = _pick_on_frontier(edits, tier)
    if edit_pick:
        models["edit"] = edit_pick["id"]
        used_pareto = True

    # Motion graphics Living Screens & hero loops require >=1080p capability.
    vids_all = _pareto("video_i2v", include_dominated=True)
    hi_vids = [
        x for x in vids_all
        if not (x.get("specs") or {}).get("resolutions")
        or any(_res_px(r) >= 1080 for r in (x.get("specs") or {}).get("resolutions") or [])
    ]
    # Recompute non-dominated frontier within >=1080p candidates
    hi_vids.sort(key=lambda x: (
        float((x.get("pricing") or {}).get("standard_unit_usd") or (x.get("pricing") or {}).get("list_unit_usd") or 1e9),
        -float(x.get("quality_score") or 0),
    ))
    hi_front, best_q = [], -math.inf
    for x in hi_vids:
        q = float(x.get("quality_score") or 0)
        if q > best_q:
            hi_front.append(x)
            best_q = q
    vid_pick = _pick_on_frontier(hi_front, tier)
    if vid_pick:
        models["video"] = vid_pick["id"]
        models["hero_video"] = vid_pick["id"]
        ress = [str(r) for r in ((vid_pick.get("specs") or {}).get("resolutions") or [])]
        if tier == "pro":
            if any(_res_px(r) == 480 for r in ress):
                models["card_resolution"] = next(r for r in ress if _res_px(r) == 480)
            elif any(_res_px(r) == 720 for r in ress):
                models["card_resolution"] = next(r for r in ress if _res_px(r) == 720)
            else:
                models["card_resolution"] = "1080p"
        used_pareto = True

    t2vs = [x for x in _pareto("video_t2v") if x.get("is_pareto")]
    sib_t2v = models["video"].replace("image-to-video", "text-to-video") if "image-to-video" in models["video"] else ""
    if sib_t2v and any(x["id"] == sib_t2v for x in t2vs):
        models["t2v"] = sib_t2v
    elif t2vs:
        t2v_pick = _pick_on_frontier(t2vs, tier)
        if t2v_pick:
            models["t2v"] = t2v_pick["id"]

    musics = [x for x in _pareto("music") if x.get("is_pareto")]
    mus_pick = _pick_on_frontier(musics, tier)
    if mus_pick:
        models["music"] = mus_pick["id"]
        used_pareto = True

    ttss = [x for x in _pareto("tts") if x.get("is_pareto") and x["id"] != "elevenlabs-tts-v4"]
    tts_pick = _pick_on_frontier(ttss, tier)
    if tts_pick:
        models["tts"] = tts_pick["id"]
        used_pareto = True

    return models, ("pareto" if used_pareto else "fallback")


def slugify(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "motion-project"


def main():
    p = argparse.ArgumentParser(description="Initialize a Motion Graphics Studio project")
    p.add_argument("title", help="Project title")
    p.add_argument("--dir", help="Target project directory (default: projects/<slug>)")
    p.add_argument("--canvas", choices=list(CANVASES), default="16:9")
    p.add_argument("--fps", type=int, default=60)
    p.add_argument("--tier", choices=("pro", "max"), default="pro")
    p.add_argument("--voice-locale", default="", help="Confirmed spoken dialect/accent BCP-47 tag (e.g. es-ES, es-MX, en-US, en-GB)")
    p.add_argument("--offline", action="store_true", help="Skip live Tokentide Pareto lookup and use fallback defaults")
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

    models, models_source = resolve_pareto_models(a.tier, offline=a.offline)

    meta = {
        "title": a.title,
        "slug": slugify(a.title),
        "canvas": a.canvas,
        "width": width,
        "height": height,
        "fps": a.fps,
        "tier": a.tier,
        "models_source": models_source,
        "models": models,
    }
    if a.voice_locale.strip():
        meta["voice_locale"] = a.voice_locale.strip()
    (root / "project.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

    if a.install:
        print(f"[init] Installing Remotion dependencies in {rem_dst}...")
        subprocess.run(["npm", "install"], cwd=str(rem_dst), check=True)

    print(f"[OK] Project ready at {root}")
    print(f"     Canvas: {a.canvas} ({width}x{height} @ {a.fps} fps) · Tier: {a.tier} · Models: {models_source}")
    print(f"     Models: images={models['image']}/{models['edit']}, videos={models['video']} (hero={models['hero_resolution']}, cards={models['card_resolution']}), music={models['music']}, sfx={models['sfx']}, tts={models.get('tts', '—')}")


if __name__ == "__main__":
    main()
