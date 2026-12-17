#!/usr/bin/env python3
"""Quote-first, resumable Tokentide asset batch runner for Motion Graphics Studio.

Default lineup:
  - Images & edits: muse-image-2 / muse-image-2-edit (1K/2K, up to 10 refs)
  - Videos:         kling-v4-5-preview-image-to-video / kling-v4-5-preview-text-to-video (480p/1080p, 3-45s, start+end frame)
  - Music & SFX:    lyria-3-pro & elevenlabs-sound-effects-v2

Usage:
  python3 media_batch.py --project P --plan P/media_plan.json --dry-run
  python3 media_batch.py --project P --plan P/media_plan.json [--lane lowtide] [--only images,videos,audio]
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import uuid
from decimal import Decimal
from pathlib import Path

import apiclient as api

SCRIPTS_DIR = Path(__file__).resolve().parent
DEFAULT_IMAGE_MODEL = "muse-image-2"
DEFAULT_EDIT_MODEL = "muse-image-2-edit"
DEFAULT_VIDEO_I2V = "kling-v4-5-preview-image-to-video"
DEFAULT_VIDEO_T2V = "kling-v4-5-preview-text-to-video"
DEFAULT_MUSIC_MODEL = "lyria-3-pro"
DEFAULT_SFX_MODEL = "elevenlabs-sound-effects-v2"


def _resolve(root: Path, rel_or_abs: str) -> Path:
    p = Path(rel_or_abs)
    return p if p.is_absolute() else (root / p)


def _img_list_price(catalog: dict, model_id: str, res: str = "2K") -> Decimal:
    entry = catalog.get(model_id) or {}
    pr = (entry.get("model_spec") or {}).get("pricing") or {}
    if isinstance(pr.get("resolutions"), dict) and res in pr["resolutions"]:
        return Decimal(str(pr["resolutions"][res]["usd"]))
    for k in ("inpaint", "generation"):
        if isinstance(pr.get(k), dict) and "usd" in pr[k]:
            return Decimal(str(pr[k]["usd"]))
    return Decimal("0.02")


def quote_plan(root: Path, plan: dict, sections: set[str], lane: str | None) -> tuple[Decimal, Decimal, Decimal]:
    mkt = api.get("/market", auth=False, retries=2).json()
    std_mult = Decimal(str((mkt.get("standard") or {}).get("multiplier") or "1"))
    lt_mult = Decimal(str((mkt.get("lowtide") or {}).get("multiplier") or std_mult))

    img_cat = {}
    if "images" in sections:
        for t in ("image", "inpaint"):
            for m in api.get(f"/models?type={t}", retries=2).json().get("data", []):
                img_cat[m["id"]] = m

    rows: list[tuple[str, str, Decimal]] = []

    if "images" in sections:
        for item in plan.get("images", []):
            mode = item.get("mode", "edit" if (item.get("image") or item.get("images")) else "generate")
            if mode == "bg-remove":
                rows.append((item["name"], "bria-bg-remover", Decimal("0.03")))
            elif mode == "upscale":
                scale = int(item.get("scale", 2))
                rows.append((item["name"], f"upscaler ({scale}x)", Decimal("0.08" if scale >= 4 else "0.02")))
            else:
                model = item.get("model") or (DEFAULT_EDIT_MODEL if mode in ("edit", "multi-edit") else DEFAULT_IMAGE_MODEL)
                res = str(item.get("resolution", "2K"))
                rows.append((item["name"], f"{model} ({res})", _img_list_price(img_cat, model, res)))

    if "videos" in sections:
        for item in plan.get("videos", []):
            has_img = bool(item.get("image") or item.get("reference_images"))
            model = item.get("model") or (DEFAULT_VIDEO_I2V if has_img else DEFAULT_VIDEO_T2V)
            dur = str(item.get("duration", "5s"))
            res = str(item.get("resolution", "1080p"))
            qbody = {"model": model, "duration": dur, "resolution": res}
            if item.get("aspect_ratio") and "kling-v4-5-preview-image-to-video" not in model:
                qbody["aspect_ratio"] = item["aspect_ratio"]
            r = api.post_json("/video/quote", qbody, retries=2).json()
            lp = Decimal(str((r.get("tokentide") or {}).get("list_cost_usd") or "0"))
            rows.append((item["name"], f"{model} ({dur} {res})", lp))

    if "audio" in sections:
        for item in plan.get("audio", []):
            kind = item.get("kind", "sfx")
            model = item.get("model") or (DEFAULT_MUSIC_MODEL if kind == "music" else DEFAULT_SFX_MODEL)
            qbody: dict = {"model": model}
            if item.get("duration_seconds") is not None:
                qbody["duration_seconds"] = item["duration_seconds"]
            r = api.post_json("/audio/quote", qbody, retries=2).json()
            lp = Decimal(str((r.get("tokentide") or {}).get("list_cost_usd") or "0"))
            rows.append((item["name"], f"{model} ({kind})", lp))

    total_list = sum((lp for _, _, lp in rows), Decimal("0"))
    total_std = (total_list * std_mult).quantize(Decimal("0.01"))
    total_lt = (total_list * lt_mult).quantize(Decimal("0.01"))

    print(f"=== Tokentide Live Quote ({len(rows)} items) ===")
    for name, desc, lp in rows:
        print(f"  {name:28s} | {desc:44s} | list=${lp:.3f} | std=${(lp * std_mult):.3f} | lowtide=${(lp * lt_mult):.3f}")
    print("-" * 104)
    print(f"  TOTAL: list=${total_list:.2f} · Standard (x{std_mult:.4f})=${total_std:.2f} · Low Tide (x{lt_mult:.4f})=${total_lt:.2f}")
    if lane == "lowtide":
        print("  Selected lane: lowtide (with standard fallback)")
    return total_list, total_std, total_lt


def run_images(root: Path, plan: dict, lane: str | None):
    img_py = str(SCRIPTS_DIR / "image.py")
    items = plan.get("images", [])
    for idx, item in enumerate(items, 1):
        out_base = _resolve(root, item["out"])
        out_base.parent.mkdir(parents=True, exist_ok=True)
        existing = out_base if out_base.suffix else out_base.with_suffix(".png")
        if existing.exists() and existing.stat().st_size > 2000:
            print(f"[img {idx}/{len(items)}] skip existing {existing.name}")
            continue
        mode = item.get("mode", "edit" if (item.get("image") or item.get("images")) else "generate")
        cmd = [sys.executable, img_py]
        if mode == "bg-remove":
            cmd += ["bg-remove", "--image", str(_resolve(root, item["image"])), "--out", str(existing)]
        elif mode == "upscale":
            cmd += ["upscale", "--image", str(_resolve(root, item["image"])), "--scale", str(item.get("scale", 2)), "--out", str(existing)]
        elif mode == "multi-edit":
            model = item.get("model") or DEFAULT_EDIT_MODEL
            cmd += ["multi-edit", "--model", model, "--out", str(out_base), "--prompt", item["prompt"]]
            for im in item.get("images", []):
                cmd += ["--image", str(_resolve(root, im))]
            if item.get("aspect_ratio"):
                cmd += ["--aspect-ratio", item["aspect_ratio"]]
            if item.get("resolution"):
                cmd += ["--resolution", str(item["resolution"])]
            cmd += ["--format", item.get("format", "png")]
        elif mode == "edit":
            model = item.get("model") or DEFAULT_EDIT_MODEL
            cmd += ["edit", "--model", model, "--image", str(_resolve(root, item["image"])),
                    "--out", str(out_base), "--prompt", item["prompt"],
                    "--aspect-ratio", item.get("aspect_ratio", "16:9"),
                    "--resolution", str(item.get("resolution", "2K")),
                    "--format", item.get("format", "png")]
        else:
            model = item.get("model") or DEFAULT_IMAGE_MODEL
            cmd += ["generate", "--model", model, "--out", str(out_base), "--prompt", item["prompt"],
                    "--aspect-ratio", item.get("aspect_ratio", "16:9"),
                    "--resolution", str(item.get("resolution", "2K")),
                    "--format", item.get("format", "png")]
        if lane:
            cmd += ["--lane", lane]
        t0 = time.time()
        print(f"[img {idx}/{len(items)}] {item['name']} ({mode})...", flush=True)
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"image failed ({item['name']}):\n{r.stdout}\n{r.stderr}")
        print(f"  [OK] {item['name']} ({time.time() - t0:.1f}s)", flush=True)


def run_videos(root: Path, plan: dict, lane: str | None, max_inflight: int = 5):
    items = plan.get("videos", [])
    if not items:
        return
    state_path = root / "logs" / "media_jobs.json"
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}

    def save():
        state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")

    def queue_one(item):
        name = item["name"]
        out_file = _resolve(root, item["out"])
        out_file.parent.mkdir(parents=True, exist_ok=True)
        if out_file.exists() and out_file.stat().st_size > 10_000:
            state[name] = {"status": "done", "file": str(out_file)}
            save()
            return
        if name in state and state[name].get("queue_id") and state[name].get("status") in ("queued", "processing"):
            return

        has_img = bool(item.get("image") or item.get("reference_images"))
        model = item.get("model") or (DEFAULT_VIDEO_I2V if has_img else DEFAULT_VIDEO_T2V)
        dur = str(item.get("duration", "5s"))
        res = str(item.get("resolution", "1080p"))
        body: dict = {"model": model, "prompt": item["prompt"], "duration": dur, "resolution": res}
        if item.get("aspect_ratio") and "kling-v4-5-preview-image-to-video" not in model:
            body["aspect_ratio"] = item["aspect_ratio"]

        n_imgs = (1 if item.get("image") else 0) + (1 if item.get("end_image") else 0) + len(item.get("reference_images") or [])
        if n_imgs:
            budget = api.per_image_budget(n_imgs, other_bytes=len(item["prompt"]) * 2 + 25_000)
            if item.get("image"):
                body["image_url"] = api.encode_image(_resolve(root, item["image"]), mode="data-url", max_side=1920, max_bytes=budget, keep_png=False)
            if item.get("end_image"):
                body["end_image_url"] = api.encode_image(_resolve(root, item["end_image"]), mode="data-url", max_side=1920, max_bytes=budget, keep_png=False)
            if item.get("reference_images"):
                body["reference_image_urls"] = [
                    api.encode_image(_resolve(root, p), mode="data-url", max_side=1920, max_bytes=budget, keep_png=False)
                    for p in item["reference_images"]
                ]

        qbody = {k: body[k] for k in ("model", "duration", "resolution", "aspect_ratio") if k in body}
        qres = api.post_json("/video/quote", qbody, retries=2).json()
        tt = qres.get("tokentide") or {}
        if tt.get("queue_open") is False:
            raise RuntimeError(f"Tokentide video queue closed right now ({tt})")
        cap = max(Decimal("0.05"), Decimal(str(tt.get("list_cost_usd") or "1")) * Decimal("1.15"))

        headers = {"Idempotency-Key": str(uuid.uuid4()), "X-Tokentide-Max-Cost-USD": f"{cap:.4f}"}
        if lane == "lowtide":
            headers["X-Tokentide-Lane"] = "lowtide"
            headers["X-Tokentide-Lowtide-Fallback"] = "standard"

        for _ in range(12):
            try:
                resp = api.post_json("/video/queue", body, headers=headers, retries=0, timeout=180)
                q_id = resp.json()["queue_id"]
                state[name] = {"status": "queued", "model": model, "queue_id": q_id, "file": str(out_file)}
                save()
                print(f"[video queued] {name} ({model} {dur} {res}) -> {q_id}", flush=True)
                return
            except api.APIError as e:
                if e.status == 429:
                    wait = float(e.headers.get("retry-after", "15")) + 2.0
                    print(f"[video pace] {name}: waiting {wait:.1f}s ({e.message[:80]})", flush=True)
                    time.sleep(wait)
                    headers["Idempotency-Key"] = str(uuid.uuid4())
                    continue
                state[name] = {"status": "failed", "error": str(e)}
                save()
                raise

    def poll_once():
        for item in items:
            name = item["name"]
            rec = state.get(name)
            if not rec or rec.get("status") in ("done", "failed") or not rec.get("queue_id"):
                continue
            try:
                r = api.post_json("/video/retrieve", {"model": rec["model"], "queue_id": rec["queue_id"], "delete_media_on_completion": False}, retries=1, timeout=180)
                if not r.is_json() and len(r.body) > 10_000:
                    Path(rec["file"]).write_bytes(r.body)
                    try:
                        api.post_json("/video/complete", {"queue_id": rec["queue_id"]}, retries=2, timeout=30)
                    except Exception:
                        pass
                    rec["status"] = "done"
                    rec["bytes"] = len(r.body)
                    save()
                    print(f"[video DONE] {name} -> {Path(rec['file']).name} ({len(r.body)//1024} KB)", flush=True)
                else:
                    rec["status"] = str(r.json().get("status", "processing")).lower()
                    save()
            except api.APIError as e:
                if e.status == 429:
                    time.sleep(float(e.headers.get("retry-after", "5")) + 1.0)
                elif e.status in (404, 422):
                    rec["status"] = "failed"
                    rec["error"] = str(e)
                    save()

    while True:
        done_c = sum(1 for i in items if state.get(i["name"], {}).get("status") == "done")
        fail_c = sum(1 for i in items if state.get(i["name"], {}).get("status") == "failed")
        if done_c + fail_c == len(items):
            if fail_c:
                raise RuntimeError(f"{fail_c} video job(s) failed; inspect {state_path}")
            break
        inflight = sum(1 for i in items if state.get(i["name"], {}).get("status") in ("queued", "processing"))
        for i in items:
            if inflight >= max_inflight:
                break
            if state.get(i["name"], {}).get("status") not in ("queued", "processing", "done", "failed"):
                queue_one(i)
                inflight += 1
                break
        poll_once()
        done_c = sum(1 for i in items if state.get(i["name"], {}).get("status") == "done")
        fail_c = sum(1 for i in items if state.get(i["name"], {}).get("status") == "failed")
        if done_c + fail_c < len(items):
            time.sleep(5)


def run_audio(root: Path, plan: dict, lane: str | None):
    aud_py = str(SCRIPTS_DIR / "audio.py")
    for item in plan.get("audio", []):
        out_file = _resolve(root, item["out"])
        out_file.parent.mkdir(parents=True, exist_ok=True)
        if out_file.exists() and out_file.stat().st_size > 2000:
            print(f"[audio] skip existing {out_file.name}")
            continue
        kind = item.get("kind", "sfx")
        model = item.get("model") or (DEFAULT_MUSIC_MODEL if kind == "music" else DEFAULT_SFX_MODEL)
        cmd = [sys.executable, aud_py, "music" if kind == "music" else "sfx",
               "--model", model, "--out", str(out_file), "--prompt", item["prompt"]]
        if item.get("duration_seconds") is not None:
            cmd += ["--duration", str(item["duration_seconds"])]
        if lane:
            cmd += ["--lane", lane]
        print(f"[audio] {item['name']} ({model})...", flush=True)
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"audio failed ({item['name']}):\n{r.stdout}\n{r.stderr}")
        print(f"  [OK] {out_file.name}", flush=True)


def main():
    p = argparse.ArgumentParser(description="Quote and run Motion Graphics Studio Tokentide asset batch")
    p.add_argument("--project", required=True)
    p.add_argument("--plan", required=True, help="Path to media_plan.json")
    p.add_argument("--lane", choices=("standard", "lowtide"), default=None)
    p.add_argument("--only", default="images,videos,audio", help="Comma subset: images,videos,audio")
    p.add_argument("--dry-run", action="store_true", help="Show live itemized quote only (no spend)")
    a = p.parse_args()

    root = Path(a.project).resolve()
    api.use_project(root)
    if a.lane:
        api.set_lane(a.lane)
    plan = json.loads(Path(a.plan).read_text(encoding="utf-8"))
    sections = {s.strip() for s in a.only.split(",") if s.strip()}

    quote_plan(root, plan, sections, a.lane)
    if a.dry_run:
        return

    if "images" in sections:
        run_images(root, plan, a.lane)
    if "videos" in sections:
        run_videos(root, plan, a.lane)
    if "audio" in sections:
        run_audio(root, plan, a.lane)
    print("[DONE] media_batch finished cleanly.")


if __name__ == "__main__":
    main()
