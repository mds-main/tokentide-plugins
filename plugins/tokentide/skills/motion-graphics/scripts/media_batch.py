#!/usr/bin/env python3
"""Quote-first, resumable Tokentide asset batch runner for Motion Graphics Studio.

Default lineup:
  - Images & edits: muse-image-2 / muse-image-2-edit (1K/2K, up to 10 refs)
  - Videos:         kling-v4-5-preview-image-to-video / kling-v4-5-preview-text-to-video (480p/1080p, 3-45s, start+end frame)
  - Music & SFX:    lyria-3-pro & elevenlabs-sound-effects-v2

Usage:
  python3 media_batch.py --project P --plan P/media_plan.json --dry-run
  python3 media_batch.py --project P --plan P/media_plan.json [--lane lowtide] [--only images,videos,audio]

Run the same command again after it was stopped, lost the network or left jobs running: what is generated or already
paid is kept or collected, never paid twice, and what failed is tried again. Video jobs live in P/logs/media_jobs.json,
music and SFX jobs in P/logs/audio_jobs.json.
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
import common
import video

SCRIPTS_DIR = Path(__file__).resolve().parent
DEFAULT_IMAGE_MODEL = "muse-image-2"
DEFAULT_EDIT_MODEL = "muse-image-2-edit"
DEFAULT_VIDEO_I2V = "kling-v4-5-preview-image-to-video"
DEFAULT_VIDEO_T2V = "kling-v4-5-preview-text-to-video"
DEFAULT_MUSIC_MODEL = "lyria-3-pro"
DEFAULT_SFX_MODEL = "elevenlabs-sound-effects-v2"
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")


def _resolve(root: Path, rel_or_abs: str) -> Path:
    p = Path(rel_or_abs)
    return p if p.is_absolute() else (root / p)


def _saved(path: Path, min_bytes: int = 2000) -> bool:
    return path.is_file() and path.stat().st_size > min_bytes


def _image(path: Path, inputs=(), min_bytes: int = 2000) -> Path | None:
    """The generated image for a planned output. The model decides the format, so `bg.png` may be saved as `bg.jpg`:
    another extension counts when it has the sidecar image.py writes, unless it is one of the item's inputs."""
    exact = path if path.suffix else path.with_suffix(".png")
    if _saved(exact, min_bytes):
        return exact
    for ext in IMAGE_EXTS:
        p = path.with_suffix(ext)
        if p not in inputs and _saved(p, min_bytes) and Path(f"{p}.json").is_file():
            return p
    return None


def _input(root: Path, rel_or_abs: str) -> Path:
    """An input image, also when an earlier item of this plan saved it in another format than planned."""
    p = _resolve(root, rel_or_abs)
    return p if p.is_file() else (_image(p, min_bytes=0) or p)


def _made_image(root: Path, item: dict) -> Path | None:
    inputs = [_input(root, x) for x in [item.get("image"), *(item.get("images") or [])] if x]
    return _image(_resolve(root, item["out"]), inputs)


def _mode(item: dict) -> str:
    return item.get("mode", "edit" if (item.get("image") or item.get("images")) else "generate")


def _img_list_price(catalog: dict, model_id: str, res: str = "2K") -> Decimal | None:
    """The catalog's list price of one image; the highest one when it doesn't price this resolution, None without any."""
    pr = ((catalog.get(model_id) or {}).get("model_spec") or {}).get("pricing") or {}
    if isinstance(pr.get("resolutions"), dict) and res in pr["resolutions"]:
        return Decimal(str(pr["resolutions"][res]["usd"]))
    for k in ("inpaint", "generation"):
        if isinstance(pr.get(k), dict) and "usd" in pr[k]:
            return Decimal(str(pr[k]["usd"]))
    usd = [v for k, v in common.flatten(pr).items() if k.lower().endswith("usd") and isinstance(v, (int, float))]
    return Decimal(str(max(usd))) if usd else None


def _project_models(root: Path | None) -> dict:
    """Live Pareto models saved by init_motion_project.py in project.json (fallback to defaults if absent)."""
    meta = common.project_meta(root) if root else {}
    return meta.get("models") if isinstance(meta.get("models"), dict) else {}


def _default_model(root: Path | None, key: str, fallback: str) -> str:
    return _project_models(root).get(key) or fallback


def _video_params(item: dict, root: Path | None = None) -> dict:
    """The price-bearing fields of a video item, as quoted and queued."""
    has_img = bool(item.get("image") or item.get("reference_images"))
    default_m = _default_model(root, "video", DEFAULT_VIDEO_I2V) if has_img else _default_model(root, "t2v", DEFAULT_VIDEO_T2V)
    body = {"model": item.get("model") or default_m,
            "duration": str(item.get("duration", "5s")), "resolution": str(item.get("resolution", "1080p"))}
    if item.get("aspect_ratio") and "kling-v4-5-preview-image-to-video" not in body["model"] and not ("seedance" in body["model"] and has_img):
        body["aspect_ratio"] = item["aspect_ratio"]
    return body


def _video_body(root: Path, item: dict) -> dict:
    body = {**_video_params(item, root), "prompt": item["prompt"]}
    refs = item.get("reference_images") or []
    n_imgs = (1 if item.get("image") else 0) + (1 if item.get("end_image") else 0) + len(refs)
    if n_imgs:
        budget = api.per_image_budget(n_imgs, other_bytes=len(item["prompt"]) * 2 + 25_000)

        def encode(rel):
            return api.encode_image(_input(root, rel), mode="data-url", max_side=1920, max_bytes=budget, keep_png=False)

        if item.get("image"):
            body["image_url"] = encode(item["image"])
        if item.get("end_image"):
            body["end_image_url"] = encode(item["end_image"])
        if refs:
            body["reference_image_urls"] = [encode(p) for p in refs]
    return body


def _audio_model(item: dict, root: Path | None = None) -> str:
    if item.get("model"):
        return item["model"]
    return (_default_model(root, "music", DEFAULT_MUSIC_MODEL)
            if item.get("kind", "sfx") == "music"
            else _default_model(root, "sfx", DEFAULT_SFX_MODEL))


# ---------------------------------------------------------------- saved jobs
def _load_jobs(path: Path) -> dict:
    """A jobs file of video.py's engine. Up to plugin 1.8.0 P/logs/media_jobs.json was {name: record}."""
    data = common.load_json(path, default={"jobs": []})
    if isinstance(data.get("jobs"), list):
        data = video.load_jobs(path, default=data)
    else:
        data = {"jobs": [{"key": name, "kind": "video", "model": rec.get("model") or "", "status": rec.get("status"),
                          **({"queue_id": rec["queue_id"]} if rec.get("queue_id") else {}), "out": rec.get("file") or "",
                          **({"last_error": rec["error"]} if rec.get("error") else {})}
                         for name, rec in data.items()]}
        for r in data["jobs"]:  # any other state it saved came from the API while the job was running
            if r.get("queue_id") and r["status"] not in ("done", "failed"):
                r["status"] = "processing"
    return data


def _job(jobs: list, name: str) -> dict | None:
    return next((r for r in reversed(jobs) if r.get("key") == name), None)


def _audio_job(root: Path, out: Path) -> dict | None:
    """The item's newest job as audio.py recorded it (its key is the output's name)."""
    jobs = _load_jobs(root / "logs" / "audio_jobs.json")["jobs"]
    return _job([r for r in jobs if _resolve(root, r.get("out") or "").with_suffix("") == out.with_suffix("")], out.stem)


def _state(root: Path, section: str, item: dict, videos: list) -> str | None:
    """Whether an item needs nothing new: "done", "running" (paid: only collected), "lost" (paid, but it can't be
    collected) or None (to be generated and paid)."""
    if section == "images":
        return "done" if _made_image(root, item) else None
    out = _resolve(root, item["out"])
    rec = (_job(videos, item["name"]) if section == "videos" else _audio_job(root, out)) or {}
    if _saved(out, 10_000 if section == "videos" else 2000) or (
            rec.get("status") == "done" and _resolve(root, rec["out"]).is_file()):
        return "done"
    return "running" if rec.get("status") in video.PENDING else "lost" if rec.get("status") == "lost" else None


def _forget_lost(root: Path):
    """--retry-lost: set the lost jobs aside, so their items are queued and paid again."""
    for path in (root / "logs" / "media_jobs.json", root / "logs" / "audio_jobs.json"):
        data = _load_jobs(path)
        for r in data["jobs"]:
            if r.get("status") == "lost":
                r.update(status="failed", key=f"{r['key']} (lost)")
        if data["jobs"]:
            common.save_json(path, data)


# ---------------------------------------------------------------- quote
def quote_plan(root: Path, plan: dict, sections: set[str], lane: str | None) -> dict:
    """Print the itemized quote. Returns {(section, item name): price on the selected lane} of the items a run would
    still pay for; a price is None when neither the catalog nor the quote gives one."""
    mkt = api.get("/market", auth=False, retries=2).json()
    std_mult = Decimal(str((mkt.get("standard") or {}).get("multiplier") or "1"))
    lt_mult = Decimal(str((mkt.get("lowtide") or {}).get("multiplier") or std_mult))

    img_cat = {}
    if "images" in sections:
        for t in ("image", "inpaint"):
            for m in api.get(f"/models?type={t}", retries=2).json().get("data", []):
                img_cat[m["id"]] = m

    rows: list[tuple[str, dict, str, Decimal | None]] = []

    if "images" in sections:
        for item in plan.get("images", []):
            mode = _mode(item)
            if mode == "bg-remove":
                rows.append(("images", item, "bria-bg-remover", Decimal("0.03")))
            elif mode == "upscale":
                scale = int(item.get("scale", 2))
                rows.append(("images", item, f"upscaler ({scale}x)", Decimal("0.08" if scale >= 4 else "0.02")))
            else:
                model = item.get("model") or (
                    _default_model(root, "edit", DEFAULT_EDIT_MODEL) if mode in ("edit", "multi-edit")
                    else _default_model(root, "image", DEFAULT_IMAGE_MODEL)
                )
                res = str(item.get("resolution", "2K"))
                rows.append(("images", item, f"{model} ({res})", _img_list_price(img_cat, model, res)))

    def listed(body, kind):
        usd = video.quote(body, kind).get("list_usd")
        return None if usd is None else Decimal(str(usd))

    if "videos" in sections:
        for item in plan.get("videos", []):
            body = _video_params(item, root)
            rows.append(("videos", item, f"{body['model']} ({body['duration']} {body['resolution']})", listed(body, "video")))

    if "audio" in sections:
        for item in plan.get("audio", []):
            body: dict = {"model": _audio_model(item, root), "prompt": item.get("prompt")}
            if item.get("duration_seconds") is not None:
                body["duration_seconds"] = item["duration_seconds"]
            rows.append(("audio", item, f"{body['model']} ({item.get('kind', 'sfx')})", listed(body, "audio")))

    videos = _load_jobs(root / "logs" / "media_jobs.json")["jobs"]
    known = [lp for *_, lp in rows if lp is not None]
    total_list = sum(known, Decimal("0"))
    to_pay = {}
    mult = lt_mult if lane == "lowtide" else std_mult
    print(f"=== Tokentide Live Quote ({len(rows)} items) ===")
    for section, item, desc, lp in rows:
        state = _state(root, section, item, videos)
        if state is None:
            to_pay[section, item["name"]] = None if lp is None else lp * mult
        price = "no price available" if lp is None else (
            f"list=${lp:.3f} | std=${(lp * std_mult):.3f} | lowtide=${(lp * lt_mult):.3f}")
        print(f"  {item['name']:28s} | {desc:44s} | {price}" + (f" | {state}" if state else ""))
    print("-" * 104)
    print(f"  TOTAL: list=${total_list:.2f} · Standard (x{std_mult:.4f})=${(total_list * std_mult):.2f} · "
          f"Low Tide (x{lt_mult:.4f})=${(total_list * lt_mult):.2f}"
          + (f" · plus {len(rows) - len(known)} item(s) without a price" if len(known) < len(rows) else ""))
    if len(to_pay) < len(rows):
        print(f"  Still to pay: {len(to_pay)} item(s), ${sum((x for x in to_pay.values() if x), Decimal('0')):.2f}")
    if lane == "lowtide":
        print("  Selected lane: lowtide (with standard fallback)")
    return to_pay


# ---------------------------------------------------------------- run
UNFINISHED = ("Run this command again to try failed items again and collect the rest; a lost one (charged, but it can't "
              "be collected) is only paid again with --retry-lost.")


def run_images(root: Path, plan: dict, lane: str | None):
    img_py = str(SCRIPTS_DIR / "image.py")
    items = plan.get("images", [])
    for idx, item in enumerate(items, 1):
        out_base = _resolve(root, item["out"])
        out_base.parent.mkdir(parents=True, exist_ok=True)
        made = _made_image(root, item)
        if made:
            print(f"[img {idx}/{len(items)}] skip existing {made.name}")
            continue
        existing = out_base if out_base.suffix else out_base.with_suffix(".png")
        mode = _mode(item)
        cmd = [sys.executable, img_py]
        if mode == "bg-remove":
            cmd += ["bg-remove", "--image", str(_input(root, item["image"])), "--out", str(existing)]
        elif mode == "upscale":
            cmd += ["upscale", "--image", str(_input(root, item["image"])), "--scale", str(item.get("scale", 2)), "--out", str(existing)]
        elif mode == "multi-edit":
            model = item.get("model") or _default_model(root, "edit", DEFAULT_EDIT_MODEL)
            cmd += ["multi-edit", "--model", model, "--out", str(out_base), "--prompt", item["prompt"],
                    "--images", *(str(_input(root, im)) for im in item.get("images", []))]
            if item.get("aspect_ratio"):
                cmd += ["--aspect-ratio", item["aspect_ratio"]]
            if item.get("resolution"):
                cmd += ["--resolution", str(item["resolution"])]
            cmd += ["--format", item.get("format", "png")]
        elif mode == "edit":
            model = item.get("model") or _default_model(root, "edit", DEFAULT_EDIT_MODEL)
            cmd += ["edit", "--model", model, "--image", str(_input(root, item["image"])),
                    "--out", str(out_base), "--prompt", item["prompt"],
                    "--aspect-ratio", item.get("aspect_ratio", "16:9"),
                    "--resolution", str(item.get("resolution", "2K")),
                    "--format", item.get("format", "png")]
        else:
            model = item.get("model") or _default_model(root, "image", DEFAULT_IMAGE_MODEL)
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


def run_videos(root: Path, plan: dict, to_pay: dict, again: str, max_inflight: int = 5):
    items = {item["name"]: item for item in plan.get("videos", [])}
    if not items:
        return
    path = root / "logs" / "media_jobs.json"
    data = _load_jobs(path)
    # A failed job was refunded or never charged, and a planned one was never sent: both are planned afresh below.
    data["jobs"] = [r for r in data["jobs"] if r.get("status") not in ("failed", "planned")]
    new = []
    for name, item in items.items():
        rec = _job(data["jobs"], name)
        if ("videos", name) in to_pay and (rec or {}).get("status") != "submitting":
            new.append({"key": name, "kind": "video", "model": _video_params(item, root)["model"], "status": "planned",
                        "out": str(item["out"]), "idempotency_key": uuid.uuid4().hex})
    quotes = [video.quote(_video_params(items[r["key"]], root)) for r in new]
    video.check_queue_open(quotes)
    for rec, q in zip(new, quotes):
        if q["usd"] is None:
            common.die(f"No price for {rec['key']}: no video queued, since nothing could cap its cost.")
        rec["quote_usd"] = q["usd"]
    data["jobs"] += new
    common.save_json(path, data)

    def rebuild(rec):
        item = items.get(rec["key"]) or common.die(f"{rec['key']} is no longer in the plan")
        return _video_body(root, item)

    video.poll(path, max_seconds=float("inf"), interval=5, max_inflight=max_inflight, rebuild=rebuild, again=again)
    jobs = common.load_json(path)["jobs"]
    left = [f"{name} ({_job(jobs, name)['status']})" for name, item in items.items()
            if _state(root, "videos", item, jobs) != "done"]
    if left:
        raise RuntimeError(f"{len(left)} video(s) not finished: {', '.join(left)}. See above and {path}. {UNFINISHED}")


def run_audio(root: Path, plan: dict, lane: str | None):
    aud_py = str(SCRIPTS_DIR / "audio.py")
    lost = []
    for item in plan.get("audio", []):
        out_file = _resolve(root, item["out"])
        out_file.parent.mkdir(parents=True, exist_ok=True)
        state = _state(root, "audio", item, [])
        if state in ("done", "lost"):
            print(f"[audio] skip {'existing' if state == 'done' else 'lost'} {out_file.name}")
            lost += [item["name"]] if state == "lost" else []
            continue
        cmd = [sys.executable, aud_py, "music" if item.get("kind", "sfx") == "music" else "sfx",
               "--model", _audio_model(item, root), "--out", str(out_file), "--prompt", item["prompt"]]
        if item.get("duration_seconds") is not None:
            cmd += ["--duration", str(item["duration_seconds"])]
        if lane:
            cmd += ["--lane", lane]
        print(f"[audio] {item['name']} ({_audio_model(item, root)})...", flush=True)
        while True:
            r = subprocess.run(cmd, capture_output=True, text=True)
            # audio.py stops waiting after 4 minutes (exit 2): the same command collects the running job. A usage
            # error exits 2 as well, and would do so forever.
            waiting = r.returncode == 2 and not r.stderr.startswith("usage:")
            if not waiting or (_audio_job(root, out_file) or {}).get("status") not in video.PENDING:
                break
        if r.returncode != 0:
            raise RuntimeError(f"audio failed ({item['name']}):\n{r.stdout}\n{r.stderr}\n{UNFINISHED}")
        print(f"  [OK] {out_file.name}", flush=True)
    if lost:
        raise RuntimeError(f"audio not finished: {', '.join(lost)} (lost). {UNFINISHED}")


def main():
    p = argparse.ArgumentParser(description="Quote and run Motion Graphics Studio Tokentide asset batch")
    p.add_argument("--project", required=True)
    p.add_argument("--plan", required=True, help="Path to media_plan.json")
    p.add_argument("--lane", choices=("standard", "lowtide"), default=None)
    p.add_argument("--only", default="images,videos,audio", help="Comma subset: images,videos,audio")
    p.add_argument("--dry-run", action="store_true", help="Show live itemized quote only (no spend)")
    p.add_argument("--retry-lost", action="store_true",
                   help="Queue and pay again the video and audio jobs marked lost (charged, but they can't be collected)")
    a = p.parse_args()

    root = Path(a.project).resolve()
    api.use_project(root)
    if a.lane:
        api.set_lane(a.lane)
    plan = json.loads(Path(a.plan).read_text(encoding="utf-8"))
    sections = {s.strip() for s in a.only.split(",") if s.strip()}
    if a.retry_lost and not a.dry_run:
        _forget_lost(root)

    to_pay = quote_plan(root, plan, sections, a.lane)
    if a.dry_run:
        return
    unpriced = [name for (_, name), usd in to_pay.items() if usd is None]
    if unpriced:
        common.die(f"No price for {', '.join(unpriced)}: nothing generated. Check the model id and resolution "
                   "(models.py show <id>), or leave the item out.")
    video.check_project_budget(root, float(sum(to_pay.values(), Decimal("0"))))

    if "images" in sections:
        run_images(root, plan, a.lane)
    if "videos" in sections:
        run_videos(root, plan, to_pay, f"python3 {Path(__file__).resolve()} --project {root} --plan {Path(a.plan).resolve()}"
                   + (f" --lane {a.lane}" if a.lane else ""))
    if "audio" in sections:
        run_audio(root, plan, a.lane)
    print("[DONE] media_batch finished cleanly.")


if __name__ == "__main__":
    try:
        main()
    except (api.APIError, RuntimeError) as e:
        common.die(str(e))
