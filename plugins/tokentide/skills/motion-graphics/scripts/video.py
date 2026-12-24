#!/usr/bin/env python3
"""Tokentide queued media jobs (video, and music/SFX via audio.py): quote -> queue -> retrieve -> complete.

  run      plan every shot x take from a video spec, quote the total, enforce budget, queue (max 6 in
           flight; the rest wait as 'planned'), then poll (time-boxed). --dry-run = quote only.
  poll     resume a jobs file: collects finished files and queues planned takes as slots free up
  status   show job states
  select   mark a take as the shot's selected clip in the spec
  quote    price a single job (free; 60 quotes/min per account)
  submit   queue a single ad-hoc job
  upscale  Topaz upscale of a finished file (needs a public https URL: bodies are capped at 4.5 MB)
  cleanup  call /video/complete for downloaded jobs not yet cleaned up

Tokentide differences vs. Venice handled here: no download_url (the finished file comes back from
retrieve), files are kept until verified (delete_media_on_completion=false, then complete), every queue
carries an Idempotency-Key and an X-Tokentide-Max-Cost-USD guard, ≤8 unfinished jobs per account,
polling ≥2 s apart, and a daily queue cutoff (~23:14 UTC video, ~23:39 UTC music) before the 00:00 UTC reset.
Jobs live in <project>/logs/<vid>_video_jobs.json (there is no endpoint to list past jobs). Every take is written
there with its key before its paid request leaves, so a command that is stopped or loses the network never pays for
it twice: `poll` picks the file up again.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import math
import re
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import apiclient as api
import common

PENDING = ("queued", "processing")
# Two more states of a paid request: "submitting" (written before it leaves, until its answer arrives) and "lost"
# (the answer with the job's id never arrived and can't be had again, so it can't be collected). Sending a
# "submitting" job again with its own Idempotency-Key never pays twice: Tokentide accepts a key once in 24 hours.
KEY_HELD_S = 23 * 3600
DUPLICATE_WAITS = (3, 12, 25)  # a request that is still running, or was refused, frees its key within these seconds
# Venice's quote schemas reject unknown fields, and Tokentide forwards free quotes as sent: send only the
# pricing fields of each job kind (the same ones Tokentide's own queue-time quote uses).
VIDEO_QUOTE_KEYS = ("model", "duration", "aspect_ratio", "resolution", "upscale_factor", "enhancement_model",
                    "target_fps", "slowdown_factor", "audio", "video_url")
AUDIO_QUOTE_KEYS = ("model", "duration_seconds", "character_count")
QUOTE_KEYS = VIDEO_QUOTE_KEYS  # cache key for video plans
MAX_INFLIGHT = 6  # Tokentide allows 8 unfinished video and music jobs per account, together; keep headroom


def norm_duration(d) -> str:
    if isinstance(d, (int, float)):
        return f"{int(round(d))}s"
    d = str(d).strip()
    return d if d.endswith("s") else f"{d}s"


def _num(s) -> float:
    m = re.search(r"[\d.]+", str(s))
    return float(m.group()) if m else 0.0


def allowed_values(entry, field):
    """The values the cached model entry lists for a request field (duration, resolution, aspect_ratio)."""
    key = {"aspect_ratio": "aspect"}.get(field, field)
    allowed = [v for v in common.spec_lookup(entry or {}, key).values() if isinstance(v, list) and v]
    return [str(x) for x in allowed[0]] if allowed else []


def explain_rejection(e, body, entry) -> str:
    """A 400 from a quote or queue, with the rejected parameter and the values the model accepts."""
    param = e.param or next((f for f in ("duration", "resolution", "aspect_ratio") if f in (e.message or "")), None)
    lines = [str(e)]
    if param and param in body:
        opts = allowed_values(entry, param)
        lines.append(f"  rejected: {param}={json.dumps(body[param])} for {body.get('model')}"
                     + (f"; accepted: {', '.join(opts)} (case-sensitive)" if opts else ""))
        lines.append(f"  fix: set video.{param} in the spec to an accepted value "
                     f"(`models.py show {body.get('model')}` lists them)")
    return "\n".join(lines)


def validate(body, entry):
    """Best-effort checks against the cached model spec. Returns (body, warnings)."""
    warns = []
    if not entry:
        return body, warns
    for field in ("duration", "resolution", "aspect_ratio"):
        opts = allowed_values(entry, field)
        if not opts or field not in body:
            continue
        exact = {o.lower(): o for o in opts}
        if str(body[field]) not in opts and str(body[field]).lower() in exact:
            body[field] = exact[str(body[field]).lower()]  # values are case-sensitive: 1080p -> 1080P
            continue
        if field == "duration":
            opts_n = {norm_duration(o): o for o in opts}
            if body[field] not in opts_n:
                best = min(opts_n, key=lambda o: abs(_num(o) - _num(body[field])))
                warns.append(f"duration {body[field]} not offered {list(opts_n)}; using {best}")
                body[field] = best
        elif str(body[field]) not in opts:
            if field == "resolution":
                best = min(opts, key=lambda o: abs(_num(o) - _num(body[field])))
                warns.append(f"resolution {body[field]} not offered {opts}; using {best}")
                body[field] = best
            else:
                warns.append(f"aspect_ratio {body[field]} not offered {opts}; omitting it")
                body.pop(field)
    limits = [v for k, v in common.spec_lookup(entry, "promptcharacter", "prompt_character", "promptlimit").items()
              if isinstance(v, (int, float))]
    limit = min(limits[0], 32000) if limits else 32000  # Tokentide caps video prompts at 32,000 chars
    if len(body.get("prompt", "")) > limit:
        common.die(f"{body['model']}: prompt is {len(body['prompt'])} chars; limit is {int(limit)}. Shorten it.")
    audio_caps = {k: v for k, v in common.spec_lookup(entry, "audio").items() if isinstance(v, bool)}
    audio_cfg = [v for k, v in audio_caps.items() if "configurable" in k.lower()]
    if "audio" in body and ((audio_cfg and not any(audio_cfg)) or (audio_caps and not any(audio_caps.values()))):
        warns.append("model does not allow configuring audio; omitting 'audio'")
        body.pop("audio")
    if "aspect_ratio" in body:
        ar_opts = allowed_values(entry, "aspect_ratio")
        constraints = ((entry.get("model_spec") or {}).get("constraints") or {})
        if isinstance(constraints.get("aspect_ratios"), list) and len(constraints["aspect_ratios"]) == 0:
            body.pop("aspect_ratio", None)
    return body, warns


_IMAGE_KEYS = {"image_url", "end_image_url", "frontal_image_url", "reference_image_urls", "reference_images",
               "image", "images"}


def _is_local_img_ref(spec, val) -> bool:
    if not isinstance(val, str) or not val.strip() or val.startswith(("http://", "https://", "data:")):
        return False
    p = spec.p(val)
    return isinstance(p, Path) and p.is_file()


def _count_nested_images(spec, obj, in_img_key=False) -> int:
    if isinstance(obj, str):
        return 1 if (in_img_key and _is_local_img_ref(spec, obj)) else 0
    if isinstance(obj, list):
        return sum(_count_nested_images(spec, x, in_img_key=in_img_key) for x in obj)
    if isinstance(obj, dict):
        return sum(_count_nested_images(spec, val, in_img_key=(k in _IMAGE_KEYS)) for k, val in obj.items())
    return 0


def _encode_nested_images(spec, obj, budget, max_side=1920, in_img_key=False):
    if isinstance(obj, str):
        if in_img_key and _is_local_img_ref(spec, obj):
            return api.encode_image(spec.p(obj), mode="data-url", max_side=max_side, max_bytes=budget, keep_png=False)
        return obj
    if isinstance(obj, list):
        return [_encode_nested_images(spec, x, budget, max_side=max_side, in_img_key=in_img_key) for x in obj]
    if isinstance(obj, dict):
        return {k: _encode_nested_images(spec, val, budget, max_side=max_side, in_img_key=(k in _IMAGE_KEYS))
                for k, val in obj.items()}
    return obj


def build_job(spec, shot, models):
    v = shot.get("video") or {}
    model = common.resolve_model(spec.root, v.get("model")) or common.die(f"{shot['id']}: video.model missing")
    prompt = v.get("prompt") or common.die(f"{shot['id']}: video.prompt missing")
    body = {"model": model, "prompt": prompt, "duration": norm_duration(v.get("duration", "5s"))}
    if v.get("negative_prompt"):
        body["negative_prompt"] = v["negative_prompt"]
    # Default clip resolution from spec -> project tier (720p on Pro, 1080p/4K on Max) -> 1080p;
    # validate() snaps to exact model casing or closest offered resolution (e.g. 720p on Seedance 2.5 Flash).
    meta = common.project_meta(spec.root)
    default_res = v.get("resolution") or meta.get("video_resolution") or "1080p"
    if default_res and allowed_values(models.get(model), "resolution"):
        body["resolution"] = default_res
    elif v.get("resolution"):
        body["resolution"] = v["resolution"]
    ar = v.get("aspect_ratio") or common.canvas_for(spec=spec)["aspect"]
    if ar:
        body["aspect_ratio"] = ar
    if v.get("audio") is not None:
        body["audio"] = bool(v["audio"])
    needs_image = any(t in model for t in ("image-to-video", "reference-to-video", "motion-control"))
    kf = shot.get("keyframe") or {}
    img = v.get("image") or kf.get("selected") or (kf.get("candidates") or [None])[0]
    ref_imgs = list(v.get("reference_images") or [])
    extra = dict(v.get("extra") or {})
    if v.get("elements") is not None and "elements" not in extra:
        extra["elements"] = v["elements"]
    max_side = int(v.get("max_input_side", 1920))
    n_imgs = (
        (1 if ("text-to-video" not in model and img) else 0)
        + (1 if v.get("end_image") else 0)
        + len(ref_imgs)
        + _count_nested_images(spec, extra)
    )
    budget = api.per_image_budget(max(1, n_imgs), other_bytes=len(prompt) * 2 + 25_000)
    if "text-to-video" not in model and img:
        body["image_url"] = api.encode_image(spec.p(img), mode="data-url", max_side=max_side,
                                             max_bytes=budget, keep_png=False)
    elif needs_image and not ref_imgs and not extra.get("elements"):
        common.die(f"{shot['id']}: {model} needs an input image (keyframe.selected, video.image, reference_images or elements)")
    if v.get("end_image"):
        body["end_image_url"] = api.encode_image(spec.p(v["end_image"]), mode="data-url", max_side=max_side,
                                                 max_bytes=budget, keep_png=False)
    if ref_imgs:
        body["reference_image_urls"] = [
            api.encode_image(spec.p(x), mode="data-url", max_side=max_side, max_bytes=budget, keep_png=False)
            for x in ref_imgs
        ]
    if extra:
        body.update(_encode_nested_images(spec, extra, budget, max_side=max_side))
    if "seedance" in model and ("image-to-video" in model or "reference-to-video" in model):
        body.pop("aspect_ratio", None)  # Seedance I2V/R2V takes the ratio from the input image
    body, warns = validate(body, models.get(model))
    if models and model not in models:
        warns.append(f"model '{model}' not in models.json — refresh with models.py or fix the id "
                     "(or your key's privacy mode hides it)")
    return body, warns


def quote_body(body, kind="video") -> dict:
    """The /quote body for a queue body: its pricing fields only. Music models priced per thousand
    characters also need `character_count` (the prompt length)."""
    q = {k: body[k] for k in (AUDIO_QUOTE_KEYS if kind == "audio" else VIDEO_QUOTE_KEYS) if k in body}
    if kind == "audio" and "character_count" not in q and isinstance(body.get("prompt"), str) and body["prompt"]:
        q["character_count"] = len(body["prompt"])
    return q


def quote(body, kind="video", lane=None) -> dict:
    """Free price check. Returns {"usd", "list_usd", "multiplier", "queue_open", "queue_closes_at",
    "retry_after_s", "lane"}. lane="standard" prices the Standard lane even when --lane lowtide is set."""
    api.throttle("quote")
    q = quote_body(body, kind)
    headers = {"X-Tokentide-Lane": "standard", "X-Tokentide-Lowtide-Fallback": "none"} if lane == "standard" else None
    resp, _ = api.post_adaptive(f"/{kind}/quote", q, droppable=("aspect_ratio", "audio", "resolution", "character_count"),
                                retries=3, headers=headers)
    j = resp.json()
    out = {"usd": None}
    if isinstance(j, (int, float)):
        out["usd"] = float(j)
        return out
    for k in ("quote", "price", "usd", "cost"):
        if isinstance(j, dict) and j.get(k) is not None and _num(j[k]):
            out["usd"] = float(_num(j[k]))
            break
    tt = j.get("tokentide") if isinstance(j, dict) else None
    if isinstance(tt, dict):
        out.update(list_usd=_maybe(tt.get("list_cost_usd")), multiplier=_maybe(tt.get("multiplier")),
                   lane=tt.get("lane"), queue_open=tt.get("queue_open"), queue_closes_at=tt.get("queue_closes_at"),
                   retry_after_s=_maybe(tt.get("retry_after_seconds")), kind=kind)
        if out["usd"] is None and tt.get("charge_usd") is not None:
            out["usd"] = _maybe(tt["charge_usd"])
    return out


def _maybe(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def jobs_file(spec) -> Path:
    return spec.root / "logs" / f"{spec.vid}_video_jobs.json"


_STANDARD_QUOTES: dict = {}


def cost_cap(rec, body):
    """X-Tokentide-Max-Cost-USD for a queue: the quote + 10%. Tokentide also holds the cap against the
    Standard re-price when Low Tide is closed and the job falls back, so on the Low Tide lane the cap
    comes from a Standard quote (otherwise every fallback would fail with 409 cost_above_limit)."""
    usd = rec.get("quote_usd")
    kind = rec.get("kind", "video")
    if api.lane_headers().get("X-Tokentide-Lane") == "lowtide":
        k = json.dumps([kind, quote_body(body, kind)], sort_keys=True)
        if k not in _STANDARD_QUOTES:
            try:
                _STANDARD_QUOTES[k] = quote(body, kind, lane="standard").get("usd")
            except api.APIError:
                _STANDARD_QUOTES[k] = None
        usd = max(x for x in (usd, _STANDARD_QUOTES[k], 0.0) if x is not None)
    return f"{math.ceil(usd * 1.10 * 100) / 100:.2f}" if usd else None


class JobLog:
    """A jobs file while its jobs are queued and polled. `note` changes a job's record and writes the file at once;
    takes are queued in parallel, so one lock covers both."""

    def __init__(self, path, data):
        self.path, self.data, self._lock = Path(path), data, threading.Lock()

    def note(self, rec, **changes):
        with self._lock:
            rec.update(changes)
            common.save_json(self.path, self.data)

    def twin(self, rec):
        """The same request as another command recorded it (a `run` still going while `poll` asks again)."""
        saved = common.load_json(self.path, default={"jobs": []})["jobs"]
        return next((r for r in saved if r.get("idempotency_key") == rec["idempotency_key"] and r.get("queue_id")), None)


_GAVE_UP = re.compile(r"HTTP (0|401|402|403|408|409|429|5\d\d)\b")


def load_jobs(path, default=None) -> dict:
    """A jobs file. Up to plugin 1.8.0 six network errors, or a revoked key, marked a running (paid) job as failed:
    such a job goes back to running, so it is collected instead of paid again."""
    data = common.load_json(path, default=default)
    for r in data["jobs"]:
        if r.get("status") == "failed" and r.get("queue_id") and _GAVE_UP.match(r.get("last_error") or ""):
            r.update(status="processing", errors=0)
    return data


def submit(rec, body, log, droppable=("negative_prompt", "audio", "aspect_ratio"), cap=None):
    """Queue one job with an idempotency key and a server-side cost cap (quote + 10%).
    When this raises APIError, rec["status"] says what is known: "planned" (refused, nothing charged), "submitting"
    (no answer: the same key can be sent again) or "lost" (`last_error` says why it can't be collected)."""
    kind = rec.get("kind", "video")
    unsure = rec.get("status") == "submitting"  # an earlier attempt went out and its answer never came
    if unsure and _key_forgotten(rec):
        log.note(rec, status="lost", last_error="Its request went out more than 23 hours ago, or at a time that wasn't "
                 "recorded, and the answer never arrived: sending it again could pay twice. The account's usage shows "
                 "whether it was charged.")
        raise api.APIError(0, rec["last_error"], uncertain=True)
    cap = cap or cost_cap(rec, body)
    log.note(rec, status="submitting", idempotency_key=rec.get("idempotency_key") or uuid.uuid4().hex,
             sent_at=rec.get("sent_at") or common.now_iso())
    headers = {"Idempotency-Key": rec["idempotency_key"]}
    if cap:
        headers["X-Tokentide-Max-Cost-USD"] = cap
    for wait in (*DUPLICATE_WAITS, None):
        try:
            resp, used = api.post_adaptive(f"/{kind}/queue", body, droppable=droppable,
                                           timeout=300, retries=4, headers=headers)
            break
        except api.APIError as e:
            if e.code != "duplicate_request":
                unsure = unsure or e.uncertain
                log.note(rec, status="submitting" if unsure else "planned", last_error=str(e)[:300],
                         sent_at=rec["sent_at"] if unsure else None)
                raise
            twin = log.twin(rec)
            if twin:
                log.note(rec, **twin)
                return rec
            if wait is None:
                _lose(rec, log)
                raise
            body, unsure = e.sent or body, True
            time.sleep(wait)
    try:
        j = resp.json()
    except api.APIError:
        j = {}
    queue_id = (j.get("queue_id") or j.get("id")) if isinstance(j, dict) else None
    if not queue_id:
        _lose(rec, log)
        raise api.APIError(resp.status, f"queue returned no queue_id: {json.dumps(j)[:300]}")
    log.note(rec, queue_id=queue_id, model=j.get("model") or rec["model"], status="queued",
             submitted_at=common.now_iso(), request=api.redact(used), charge_usd=resp.charge_usd, last_error=None)
    api.log_call(kind, f"/{kind}/queue", model=rec["model"], usd=rec.get("quote_usd"), resp=resp,
                 queue_id=rec["queue_id"], key=rec["key"])
    return rec


def _lose(rec, log):
    """Tokentide holds the key, so it accepted the job; its quote counts as spent."""
    log.note(rec, status="lost", last_error="Tokentide accepted and charged this job, but the answer with its id never "
             "arrived, so it can't be collected. The account's usage shows the charge.")
    kind = rec.get("kind", "video")
    api.log_call(kind, f"/{kind}/queue", model=rec["model"], usd=rec.get("quote_usd"), key=rec["key"], lost=True)


def _key_forgotten(rec) -> bool:
    """Whether Tokentide may no longer hold this job's key, so that sending it again could pay twice."""
    try:
        sent = _dt.datetime.fromisoformat(rec["sent_at"])
    except (KeyError, TypeError, ValueError):
        return True
    return (_dt.datetime.now(_dt.timezone.utc) - sent).total_seconds() > KEY_HELD_S


def retrieve_once(rec, dest: Path):
    kind = rec.get("kind", "video")
    resp = api.post_json(f"/{kind}/retrieve", {"model": rec["model"], "queue_id": rec["queue_id"],
                                                "delete_media_on_completion": False}, timeout=600, retries=3)
    if not resp.is_json():
        ext = api.sniff(resp.body)[0]
        if ext and dest.suffix.lstrip(".") != ext and kind == "audio":
            dest = dest.with_suffix("." + ext)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(resp.body)
        return "done", {"path": dest}
    j = resp.json()
    st = str(j.get("status", "")).upper()
    if st in ("FAILED", "ERROR", "CANCELLED", "CANCELED", "REJECTED"):
        return "failed", j
    return "processing", j


def complete(rec):
    kind = rec.get("kind", "video")
    try:
        api.post_adaptive(f"/{kind}/complete", {"queue_id": rec["queue_id"], "model": rec["model"]},
                          droppable=("model",), retries=2, timeout=60)
        rec["completed"] = True
    except api.APIError as e:
        rec["complete_error"] = str(e)[:200]


def _rebuild(rec, root, models_cache):
    """Rebuild a planned job's body from its spec (bodies carry images, so they aren't stored)."""
    if rec.get("body_file"):
        return common.load_json(Path(root) / rec["body_file"])
    spec = common.Spec(Path(root) / rec["spec"])
    body, _ = build_job(spec, spec.shot(rec["shot"]), models_cache)
    return body


def _can_resend(rec) -> bool:
    """Whether poll can rebuild the request by itself: a spec's takes, not other commands' jobs (submit, audio.py…)."""
    return bool(rec.get("body_file") or (rec.get("spec") and rec.get("shot")))


def _to_queue(data, held=()) -> list:
    """What poll still has to queue: requests that got no answer first, then the planned takes."""
    return [r for status in ("submitting", "planned") for r in data["jobs"]
            if r.get("status") == status and id(r) not in held]


def _not_queued(rec, e, log) -> bool:
    """Say what a failed queue request means for its take. True: the next takes would get the same answer now."""
    if rec["status"] == "lost":
        print(f"  {rec['key']}: {rec['last_error']}")
        return False
    if e.status == 401:
        raise e  # every other call fails too; the message says how to link the scripts again
    why = (e.message or e.code or "refused").splitlines()[0][:220]
    if rec["status"] == "submitting":
        print(f"  {rec['key']}: not confirmed ({why}). It keeps its key: asking again never pays twice.")
        return e.status == 0 or e.code == "rate_limited"
    if e.code == "rate_limited":
        print(f"  {rec['key']}: {why} Will retry next poll.")
        return True
    if e.code == "epoch_rollover":
        print(f"  {rec['key']}: queue closed for the daily reset (00:00 UTC); re-run poll after midnight UTC")
        return True
    log.note(rec, status="failed")
    print(f"queue FAILED {rec['key']}: {e}")
    return False


def _fill_slots(data, rebuild, max_inflight, log, held):
    inflight = [r for r in data["jobs"] if r.get("status") in PENDING]
    todo = _to_queue(data, held)[: max(0, max_inflight - len(inflight))]
    for rec in todo:
        unsure = rec["status"] == "submitting"
        try:
            submit(rec, rebuild(rec), log)
            print(f"queued {rec['key']} ({rec['model']}) id={rec['queue_id']}")
        except api.APIError as e:
            if e.code == "epoch_rollover":
                held.update(id(r) for r in _to_queue(data))  # the queue reopens after the reset, not in seconds
            if _not_queued(rec, e, log):
                break
            if rec["status"] == "submitting":
                held.add(id(rec))  # refused for another reason: ask again in the next poll, not every few seconds
        except SystemExit as e:
            if unsure:
                held.add(id(rec))
                print(f"  {rec['key']}: not confirmed, and its request can't be rebuilt ({e})")
            else:
                log.note(rec, status="failed", last_error=f"rebuild failed: {e}")


def poll(path: Path, max_seconds=240, interval=7.0, max_inflight=MAX_INFLIGHT, rebuild=None, again=None) -> int:
    """Queue what is planned, collect what is finished. A command with jobs of its own (media_batch.py) passes how to
    `rebuild` a record's request body and the command to run `again`."""
    path = Path(path)
    data = load_jobs(path)
    root = path.resolve().parent.parent
    if not (root / "project.json").is_file():
        root = Path(data.get("root") or root)
    api.use_project(root)
    log, held = JobLog(path, data), set()
    if not rebuild:
        models = common.load_models(root)
        rebuild = lambda rec: _rebuild(rec, root, models)  # noqa: E731
        held = {id(r) for r in _to_queue(data) if not _can_resend(r)}
    interval = max(interval, 2.5)  # Tokentide: ≥2 s between polls per job
    t0 = time.time()
    while True:
        _fill_slots(data, rebuild, max_inflight, log, held)
        common.save_json(path, data)
        pending = [r for r in data["jobs"] if r.get("status") in PENDING]
        if not pending and not _to_queue(data, held):
            break
        for rec in pending:
            dest = root / rec["out"]
            try:
                state, info = retrieve_once(rec, dest)
            except api.APIError as e:
                # Only an answer about the job itself ends it. An outage, a limit or a revoked key says nothing
                # about a job that is running and paid for: it stays, and the next poll asks again.
                log.note(rec, errors=rec.get("errors", 0) + 1, last_error=str(e)[:300])
                if e.status == 401:
                    raise
                if e.status == 404:
                    log.note(rec, status="failed", last_error=(
                        "job not found — Tokentide refunds failed jobs automatically (then 404), or the "
                        "media expired; check usage. " + rec["last_error"]))
                elif e.status in (400, 410, 422):
                    log.note(rec, status="failed")
                if rec["status"] == "failed":
                    common.log(f"[{rec['key']}] FAILED: {rec['last_error'][:200]}")
                continue
            if state == "done":
                dest = info["path"]
                pr = common.probe(dest)
                if not pr["duration"]:
                    log.note(rec, errors=rec.get("errors", 0) + 1,
                             last_error="downloaded file unreadable; will retrieve again")
                    continue
                rec["out"] = str(Path(dest).resolve().relative_to(root.resolve())) if str(dest).startswith(str(root)) else str(dest)
                rec.update(status="done", finished_at=common.now_iso(), errors=0, last_error=None,
                           probe={k: pr[k] for k in ("duration", "width", "height", "fps", "has_audio")})
                complete(rec)
                print(f"[{rec['key']}] done -> {rec['out']} ({pr['duration']:.1f}s"
                      + (f" {pr['width']}x{pr['height']}" if pr["width"] else "") + ")")
            elif state == "failed":
                rec.update(status="failed", last_error=json.dumps(info)[:300])
                print(f"[{rec['key']}] FAILED: {rec['last_error']}")
            else:
                rec.update(status="processing", errors=0, last_error=None)
                avg, el = info.get("average_execution_time"), info.get("execution_duration")
                if avg and el is not None:
                    rec["eta_s"] = max(0, round((avg - el) / 1000))
            common.save_json(path, data)
        if not any(r.get("status") in PENDING for r in data["jobs"]) and not _to_queue(data, held):
            break
        if time.time() - t0 >= max_seconds:
            break
        time.sleep(interval)
    _sync_spec(data, root)
    return _summary(data, path, again)


def _sync_spec(data, root):
    if not data.get("spec"):
        return
    spec = common.Spec(root / data["spec"])
    changed = False
    for rec in data["jobs"]:
        if rec.get("status") != "done":
            continue
        target = rec.get("target")
        if target == "music":
            spec.data.setdefault("music", {})["file"] = rec["out"]
            changed = True
        elif target == "voiceover":
            spec.data.setdefault("voiceover", {})["file"] = rec["out"]
            changed = True
        elif target and target.startswith("sfx:"):
            i = int(target.split(":", 1)[1])
            if i < len(spec.data.get("sfx", [])):
                spec.data["sfx"][i]["file"] = rec["out"]
                changed = True
        elif rec.get("shot"):
            v = spec.shot(rec["shot"]).setdefault("video", {})
            cands = v.setdefault("candidates", [])
            if rec["out"] not in cands:
                cands.append(rec["out"])
                changed = True
    if changed:
        spec.save()


def _summary(data, path, again=None) -> int:
    jobs = data["jobs"]
    done = [r for r in jobs if r.get("status") == "done"]
    pend = [r for r in jobs if r.get("status") in PENDING]
    plan = [r for r in jobs if r.get("status") == "planned"]
    unsure = [r for r in jobs if r.get("status") == "submitting"]
    lost = [r for r in jobs if r.get("status") == "lost"]
    fail = [r for r in jobs if r.get("status") == "failed"]
    spent = sum(r.get("charge_usd") or 0 for r in jobs if r.get("queue_id"))
    print(f"\nJobs: {len(done)} done, {len(pend)} running, {len(plan)} waiting for a slot, {len(fail)} failed"
          + (f", {len(unsure)} not confirmed" if unsure else "") + (f", {len(lost)} lost" if lost else "")
          + f" · charged ${spent:.2f}  ({path})")
    for r in pend:
        err = (r.get("last_error") or "").splitlines()
        print(f"  running {r['key']} ({r['model']}) eta~{r.get('eta_s', '?')}s"
              + (f" · last answer: {err[0][:160]}" if err else ""))
    others = [r for r in unsure + plan if not again and not _can_resend(r)]  # only their own command can queue them
    for r in unsure:
        how = "run the command that queued it once more, unchanged" if r in others else "the next run asks again"
        print(f"  not confirmed {r['key']}: no answer to its queue request; {how} (same key, never paid twice)")
    for r in lost:
        print(f"  lost    {r['key']}: {r.get('last_error') or ''}")
    for r in fail:
        print(f"  failed  {r['key']}: {(r.get('last_error') or '')[:160]}")
    if pend or len(unsure + plan) > len(others):
        again = again or f"python3 {Path(__file__).resolve()} poll --jobs {Path(path).resolve()}"
        print(f"Re-run to keep polling (safe, never pays for a take twice): {again}")
        return 2
    return 1 if (fail or lost or others) and not done else 0


def check_queue_open(quotes):
    """Stop before queueing when Tokentide says the queue is closed: after the daily cutoff (video ~23:14 UTC,
    music ~23:39 UTC, until the 00:00 UTC reset), or while capacity is sold out, paused or shed."""
    closed = [q for q in quotes if q and q.get("queue_open") is False]
    if closed:
        q = closed[0]
        cutoff = "~23:39 UTC" if q.get("kind") == "audio" else "~23:14 UTC"
        wait = q.get("retry_after_s")
        when = f"; retry in about {int(wait) // 60} min {int(wait) % 60} s" if wait else ""
        common.die(f"Tokentide's queue is closed right now{when}. After the daily cutoff ({cutoff}) it reopens just "
                   "after the 00:00 UTC reset; otherwise capacity is briefly sold out or paused. Quotes still work.",
                   code=4)


def check_project_budget(root, usd):
    """Stop before spending more than the project's budget (project.json `budget_usd`, less the ledger's spend)."""
    cap = common.project_meta(root).get("budget_usd")
    if cap is None:
        return
    remaining = float(cap) - common.spent_usd(root)
    if usd > remaining:
        common.die(f"Quote ${usd:.2f} exceeds the remaining project budget ${remaining:.2f} "
                   f"(cap ${float(cap):.2f}). Ask the user before raising it in project.json.", code=3)


def cmd_run(a):
    spec = common.Spec(a.spec)
    api.use_project(spec.root)
    api.set_lane(a.lane)
    models = common.load_models(spec.root, a.models)
    path = jobs_file(spec)
    data = load_jobs(path, default={"spec": spec.rel(spec.path), "root": str(spec.root), "jobs": []})
    plan, unfinished = [], False
    for shot in spec.shots(a.shots):
        v = shot.get("video")
        if not v:
            continue
        existing = [r for r in data["jobs"] if r.get("shot") == shot["id"] and r.get("status") != "failed"]
        takes = a.takes or int(v.get("takes", 2))
        if v.get("selected") and not a.force:
            print(f"{shot['id']}: clip already selected ({v['selected']}); --force to generate more")
            continue
        if existing and not a.force:
            lost = sum(r.get("status") == "lost" for r in existing)
            print(f"{shot['id']}: {len(existing)} take(s) already planned/queued/done"
                  + (f" ({lost} lost: charged, can't be collected)" if lost else "")
                  + f"; --force to add {takes} more")
            unfinished = unfinished or any(r["status"] not in ("done", "lost") for r in existing)
            continue
        body, warns = build_job(spec, shot, models)
        for w in warns:
            print(f"  ! {shot['id']}: {w}")
        start = max([r.get("take", 0) for r in data["jobs"] if r.get("shot") == shot["id"]], default=0) + 1
        for t in range(start, start + takes):
            key = f"{shot['id']}_t{t}"
            plan.append(({"key": key, "kind": "video", "shot": shot["id"], "take": t, "model": body["model"],
                          "spec": spec.rel(spec.path), "out": f"clips/{spec.vid}_{key}.mp4"}, dict(body)))
    if not plan:
        print("Nothing to generate." + (f" Collect the unfinished takes: python3 {Path(__file__).resolve()} poll --jobs "
                                        f"{path.resolve()}" if unfinished else ""))
        return
    cache, total, list_total, unknown, quotes = {}, 0.0, 0.0, 0, []
    for rec, body in plan:
        k = json.dumps(quote_body(body), sort_keys=True)
        if k not in cache:
            try:
                cache[k] = quote(body)
            except api.APIError as e:
                common.die(f"Quote failed for {rec['key']} ({body['model']}): "
                           + (explain_rejection(e, body, models.get(body["model"])) if e.status == 400 else str(e)))
        q = cache[k]
        quotes.append(q)
        rec["quote_usd"] = q.get("usd")
        if q.get("usd") is None:
            unknown += 1
        else:
            total += q["usd"]
            list_total += q.get("list_usd") or q["usd"]
    print(f"{'take':<12}{'model':<44}{'dur':>5}{'res':>7}{'audio':>7}{'usd':>8}")
    for rec, body in plan:
        qv = rec["quote_usd"]
        print(f"{rec['key']:<12}{body['model'][:43]:<44}{body['duration']:>5}{str(body.get('resolution', '-')):>7}"
              f"{str(body.get('audio', '-')):>7}{(f'{qv:.2f}' if qv is not None else '?'):>8}")
    mult = next((q.get("multiplier") for q in quotes if q.get("multiplier")), None)
    print(f"Quoted total: ${total:.2f}" + (f" (+{unknown} unquoted)" if unknown else "")
          + (f" · official API list ${list_total:.2f}, multiplier {mult:.3f}" if mult else "")
          + (f" · lane {a.lane}" if a.lane else ""))
    limit = a.max_usd if a.max_usd is not None else spec.data.get("budget_usd")
    if limit is not None and total > float(limit):
        common.die(f"Quote ${total:.2f} exceeds the video budget ${float(limit):.2f}. Fewer takes/shorter clips/"
                   f"lower resolution/cheaper model/Low Tide lane, or raise budget_usd / pass --max-usd.", code=3)
    check_project_budget(spec.root, total)
    if a.dry_run:
        print("Dry run: nothing queued. (Prices follow Tokentide's tide table: cheapest late in the UTC day; "
              "--lane lowtide is cheaper when open.)")
        return
    if unknown:
        common.die(f"Tokentide gave no price for {unknown} take(s): nothing queued, since nothing could cap their cost.")
    check_queue_open(quotes)
    free = max(0, a.max_inflight - len([r for r in data["jobs"] if r.get("status") in PENDING]))
    now_items, later = plan[:free], plan[free:]
    log = JobLog(path, data)
    for rec, _ in plan:
        rec.update(status="planned", idempotency_key=uuid.uuid4().hex)
    data["jobs"] += [rec for rec, _ in plan]
    common.save_json(path, data)  # before anything is paid: a stopped run leaves its takes to poll
    with ThreadPoolExecutor(max_workers=max(1, min(3, len(now_items)))) as ex:
        futs = [ex.submit(submit, rec, body, log) for rec, body in now_items]
        for (rec, _), f in zip(now_items, futs):
            try:
                f.result()
                print(f"queued {rec['key']} ({rec['model']}) id={rec['queue_id']}")
            except api.APIError as e:
                _not_queued(rec, e, log)
    if later:
        print(f"{len(later)} take(s) wait for a free slot (max {a.max_inflight} unfinished jobs); poll queues them.")
    sys.exit(poll(path, a.poll_seconds, a.interval, a.max_inflight))


def cmd_poll(a):
    api.set_lane(a.lane)
    sys.exit(poll(Path(a.jobs), a.max_seconds, a.interval, a.max_inflight))


def cmd_status(a):
    data = load_jobs(a.jobs)
    for r in data["jobs"]:
        print(f"{r['key']:<12}{r.get('status', '?'):<11}{r['model']:<44}{r.get('charge_usd') or r.get('quote_usd') or '':<8}{r['out']}")


def cmd_select(a):
    spec = common.Spec(a.spec)
    v = spec.shot(a.shot).setdefault("video", {})
    if a.file:
        chosen = spec.rel(spec.p(a.file))
    else:
        match = [c for c in v.get("candidates", []) if c.endswith(f"_t{a.take}.mp4")]
        if not match:
            common.die(f"No take {a.take} for {a.shot}. Candidates: {v.get('candidates')}")
        chosen = match[0]
    v["selected"] = chosen
    spec.save()
    print(f"{a.shot}: video.selected = {chosen}")


def adhoc_body(a):
    anchor = Path(a.out).resolve().parent if getattr(a, "out", None) else Path.cwd()
    model = common.resolve_model(common.find_project_root(anchor), a.model)
    body = {"model": model, "duration": norm_duration(a.duration)}
    if a.prompt:
        body["prompt"] = a.prompt
    for k, val in (("resolution", a.resolution), ("aspect_ratio", a.aspect_ratio), ("negative_prompt", a.negative)):
        if val:
            body[k] = val
    if a.audio is not None:
        body["audio"] = a.audio
    n = 1 + (1 if a.end_image else 0)
    if a.image:
        body["image_url"] = api.encode_image(a.image, mode="data-url", max_side=1920,
                                             max_bytes=api.per_image_budget(n), keep_png=False)
    if a.end_image:
        body["end_image_url"] = api.encode_image(a.end_image, mode="data-url", max_side=1920,
                                                 max_bytes=api.per_image_budget(n), keep_png=False)
    body.update(common.kv_pairs(a.set))
    return body


def cmd_quote(a):
    api.set_lane(a.lane)
    body = adhoc_body(a)
    try:
        q = quote(body)
    except api.APIError as e:
        if e.status != 400:
            raise
        common.die(explain_rejection(e, body, common.load_models(None, getattr(a, "models", None)).get(body["model"])))
    print(json.dumps(q, indent=2))


def adhoc_submit(body, out, jobs, key, kind="video", target=None, spec_rel=None):
    """Queue a single job, once: the same request for the same output while it is unfinished is collected, not paid
    again. Nothing is queued without a price (it caps the charge) or over the project's budget."""
    out = Path(out).resolve()
    root = common.find_project_root(out.parent) or out.parent
    path = Path(jobs) if jobs else root / "logs" / f"adhoc_{kind}_jobs.json"
    data = load_jobs(path, default={"root": str(root), "jobs": []})
    if spec_rel:
        data["spec"] = spec_rel
    try:
        rel = str(out.relative_to(root))
    except ValueError:
        rel = str(out)
    name, sha = key or out.stem, hashlib.sha256(json.dumps(body, sort_keys=True).encode("utf-8")).hexdigest()
    log = JobLog(path, data)
    rec = next((r for r in data["jobs"] if r.get("key") == name and r.get("status") in (*PENDING, "submitting")
                and (r["body_sha"] == sha if r.get("body_sha") else r.get("request") == api.redact(body))), None)
    if rec and rec["status"] in PENDING:
        print(f"{name} is already queued with this request (id={rec['queue_id']}): collecting it, not paying again")
        log.note(rec)
        return path
    if not rec:
        q = quote(body, kind)
        if q.get("usd") is None:
            common.die(f"Tokentide gave no price for {body['model']}: nothing queued, since nothing could cap its cost.")
        check_queue_open([q])
        check_project_budget(root, q["usd"])
        rec = {"key": name, "kind": kind, "model": body["model"], "out": rel, "quote_usd": q["usd"], "body_sha": sha}
        if target:
            rec["target"] = target
        data["jobs"].append(rec)
    try:
        submit(rec, body, log)
    except api.APIError as e:
        if rec["status"] == "planned":  # refused: nothing to collect
            data["jobs"].remove(rec)
            common.save_json(path, data)
            raise
        if rec["status"] == "lost":
            common.die(f"{name}: {rec['last_error']} Running this command again queues and pays a new job.")
        common.die(f"{e}\n{name}: no answer to the queue request, so the job may be running. Run this command again, "
                   "unchanged: it keeps the job's key, so it never pays twice.")
    print(f"queued {rec['key']} id={rec['queue_id']} quote=${rec['quote_usd']}")
    return path


def cmd_submit(a):
    api.set_lane(a.lane)
    api.use_project(common.find_project_root(Path(a.out).resolve().parent))
    path = adhoc_submit(adhoc_body(a), a.out, a.jobs, a.key)
    sys.exit(poll(path, a.poll_seconds, a.interval))


def cmd_upscale(a):
    api.use_project(common.find_project_root(Path(a.out).resolve().parent))
    if a.video.startswith("http"):
        url, dur = a.video, a.duration
    else:
        src = Path(a.video)
        dur = a.duration or common.probe(src)["duration"]
        url = api.encode_file_data_url(src)  # dies with guidance when over the 4.5 MB body limit
    body = {"model": a.model, "video_url": url, "upscale_factor": a.factor, "duration": norm_duration(max(1, round(dur or 5)))}
    body.update(common.kv_pairs(a.set))
    path = adhoc_submit(body, a.out, a.jobs, a.key or "upscale")
    sys.exit(poll(path, a.poll_seconds, a.interval))


def cmd_cleanup(a):
    data = common.load_json(a.jobs)
    for r in data["jobs"]:
        if r.get("status") == "done" and not r.get("completed"):
            complete(r)
            print(f"completed {r['key']}: {r.get('completed', False)}")
    common.save_json(a.jobs, data)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--spec", required=True)
    r.add_argument("--shots", help="comma-separated shot ids (default all)")
    r.add_argument("--takes", type=int, help="takes per shot (default video.takes or 2)")
    r.add_argument("--max-usd", type=float, help="abort if the quoted total exceeds this")
    r.add_argument("--models", help="models.json path (default <project>/models.json)")
    r.add_argument("--lane", choices=["standard", "lowtide"], help="lowtide = cheaper best-effort lane (falls back to standard)")
    r.add_argument("--max-inflight", type=int, default=MAX_INFLIGHT, help="unfinished jobs at once (Tokentide max 8)")
    r.add_argument("--dry-run", action="store_true", help="quote only")
    r.add_argument("--force", action="store_true", help="add takes even if some exist/selected")
    r.add_argument("--poll-seconds", type=int, default=240, help="time box for polling in this call")
    r.add_argument("--interval", type=float, default=7.0)
    p = sub.add_parser("poll")
    p.add_argument("--jobs", required=True)
    p.add_argument("--max-seconds", type=int, default=240)
    p.add_argument("--interval", type=float, default=7.0)
    p.add_argument("--max-inflight", type=int, default=MAX_INFLIGHT)
    p.add_argument("--lane", choices=["standard", "lowtide"])
    s = sub.add_parser("status")
    s.add_argument("--jobs", required=True)
    se = sub.add_parser("select")
    se.add_argument("--spec", required=True)
    se.add_argument("--shot", required=True)
    se.add_argument("--take", type=int)
    se.add_argument("--file")
    for name in ("quote", "submit"):
        q = sub.add_parser(name)
        q.add_argument("--model", required=True)
        q.add_argument("--prompt")
        q.add_argument("--duration", default="5s")
        q.add_argument("--resolution")
        q.add_argument("--aspect-ratio")
        q.add_argument("--negative")
        q.add_argument("--audio", type=lambda x: x.lower() == "true", help="true|false")
        q.add_argument("--image", help="local file (shrunk to fit 4.5 MB) or public https URL")
        q.add_argument("--end-image")
        q.add_argument("--lane", choices=["standard", "lowtide"])
        q.add_argument("--set", action="append", help="extra field key=value (JSON ok), e.g. elements=[...]")
        if name == "quote":
            q.add_argument("--models", help="models.json, to list the accepted values when a value is rejected")
        if name == "submit":
            q.add_argument("--out", required=True)
            q.add_argument("--jobs")
            q.add_argument("--key")
            q.add_argument("--poll-seconds", type=int, default=240)
            q.add_argument("--interval", type=float, default=7.0)
    u = sub.add_parser("upscale")
    u.add_argument("--video", required=True, help="public https URL (local files only if under ~3 MB)")
    u.add_argument("--duration", type=float, help="clip length in seconds (needed for URLs)")
    u.add_argument("--out", required=True)
    u.add_argument("--model", default="topaz-video-upscale")
    u.add_argument("--factor", type=int, default=2)
    u.add_argument("--set", action="append")
    u.add_argument("--jobs")
    u.add_argument("--key")
    u.add_argument("--poll-seconds", type=int, default=240)
    u.add_argument("--interval", type=float, default=7.0)
    c = sub.add_parser("cleanup")
    c.add_argument("--jobs", required=True)
    a = ap.parse_args()
    {"run": cmd_run, "poll": cmd_poll, "status": cmd_status, "select": cmd_select, "quote": cmd_quote,
     "submit": cmd_submit, "upscale": cmd_upscale, "cleanup": cmd_cleanup}[a.cmd](a)


if __name__ == "__main__":
    try:
        main()
    except api.APIError as e:
        common.die(str(e))
