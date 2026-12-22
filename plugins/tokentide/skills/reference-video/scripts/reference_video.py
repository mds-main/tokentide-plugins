#!/usr/bin/env python3
"""Quote once, direct one take at a time, then edit only reviewed takes. All paths relative to plan.json."""

from __future__ import annotations

import argparse
import sys
import tempfile
from decimal import ROUND_DOWN, Decimal, InvalidOperation
from pathlib import Path

import edit
from references import Plan, audio_limits, compile_shot, digest, file_digest, mode, require, text
from shared import api, common, video


def catalog(public=False, cache=None):
    rows = common.load_json(cache) if cache else api.get("/models?type=video", auth=not public).json()
    return {m["id"]: m["model_spec"] for m in rows["data"] if mode(m["id"]) and not m["model_spec"].get("offline")}


def show_models(models, model=None):
    if model:
        require(model in models, f"{model} unavailable")
        print(models[model])
        return
    for mid, spec in models.items():
        caps = spec["constraints"]
        limits = audio_limits(mid, caps)
        if mode(mid) != "reference" and not limits and not caps.get("keyframes") and not caps.get("supports_keyframes"):
            continue
        donor = "paired voice" if caps.get("per_reference_audio") else f"{limits[0]} audio" if limits else "no donor"
        print(mid, donor, spec.get("privacy", ""), ", ".join(caps.get("resolutions", [])), spec.get("description", ""))


def usd(value):
    d = Decimal(str(value))
    require(d.is_finite() and d > 0, "Expected a positive USD amount")
    return d


def cost(state):
    charges = (job.get("charge") or job.get("charge_usd") for job in state["jobs"])
    return sum((usd(charge) for charge in charges if charge is not None), Decimal(0))


def price(body):
    api.throttle("quote")
    # Quote only price-bearing parameters. Never send prompts or references to quote.
    data = api.post_json("/video/quote", video.quote_body(body)).json()["tokentide"]
    if not data["queue_open"]:
        print("Queue closed. Check availability again before generating.")
    return usd(data["charge_usd"])


def preflight(plan, state, models, quote):
    specs, rates = {}, {}
    total = cost(state)
    print(f"{plan.duration:g}s at {plan.fps} fps, {plan.w}×{plan.h}. Already charged ${total}.")
    for i, shot in enumerate(plan.shots):
        mid = plan.model(shot)
        require(mid in models, f"{mid} unavailable. Check models and the linked key's privacy mode.")
        specs[mid] = models[mid]
        body, native = compile_shot(plan, i, models[mid])
        sid = shot["id"]
        print(f"\n{sid} · {mid} · {shot['duration']} · {'keep' if native else 'mute'} generated audio")
        if shot.get("carry"):
            print("  The selected previous shot's last kept still will be attached at generation.")
        print(body["prompt"])
        if quote:
            rate = price(body)
            rates[sid] = str(rate)
            remaining = shot.get("takes", 1) - sum(
                j["shot"] == sid and j["take"] <= shot.get("takes", 1) and j["status"] != "submitting"
                for j in state["jobs"]
            )
            total += remaining * rate
            print(f"  {remaining} new take(s) × ${rate} = ${remaining * rate}")
    if quote:
        common.save_json(plan.log / "quote.json", {"fingerprint": plan.fingerprint(), "specs": specs, "rates": rates})
        print(f"Total including prior charges ${total}. Nothing queued. Confirm the full plan and ceiling before run.")


def job_for(state, sid, take):
    return next((j for j in state["jobs"] if j["shot"] == sid and j["take"] == take), None)


def selection(plan, state, i):
    sid = plan.ids[i]
    pick = state["selected"].get(sid)
    require(pick, f"{sid}: review and select a take first")
    job = job_for(state, sid, pick["take"])
    require(job and job["status"] == "done", f"{sid}: take incomplete")
    clip = plan.dir / job["out"]
    require(file_digest(clip) == pick["sha"], f"{sid}: selected clip changed. Review again.")
    return clip, job


def request_body(plan, state, specs, i):
    shot = plan.shots[i]
    with tempfile.TemporaryDirectory() as tmp:
        still = None
        if shot.get("carry"):
            clip, _ = selection(plan, state, i - 1)
            still = Path(tmp) / "handoff.png"
            edit.frame(clip, plan.timeline[i - 1]["source_out"], still, before=True)
        return compile_shot(plan, i, specs[plan.model(shot)], still)


def reviewed(plan, state, specs, count, first=0):
    selected = []
    for i in range(first, count):
        clip, job = selection(plan, state, i)
        body, native = request_body(plan, state, specs, i)
        require(digest(body) == job["request_sha"], f"{job['shot']}: plan or handoff changed. Re-evaluate this shot.")
        require(
            state["selected"][job["shot"]]["edit"] == edit_signature(plan, i, native),
            f"{job['shot']}: edit changed. Review and reselect the take with the new cut.",
        )
        selected.append((clip, native))
    return selected


def run(plan, state, jobs, quote, i, take, cap):
    sid = plan.ids[i]
    require(1 <= take <= plan.shots[i].get("takes", 1), "Take outside quoted plan")
    existing = job_for(state, sid, take)
    if existing and existing["status"] != "submitting":
        print(f"{existing['key']} already {existing['status']}. Nothing submitted. Poll or review the saved job.")
        return
    require(
        all(j["status"] in ("done", "failed", "lost") or j is existing for j in state["jobs"]),
        "A job is in progress. Poll it first. Settle one marked submitting by running its shot and take again.",
    )
    if plan.shots[i].get("carry"):
        first = i - 1
        while plan.shots[first].get("carry"):
            first -= 1
        reviewed(plan, state, quote["specs"], i, first)
    body, _ = request_body(plan, state, quote["specs"], i)
    limit = usd(cap) - cost(state)
    rate = usd(quote["rates"][sid])
    require(rate <= limit, f"Quoted take ${rate} exceeds remaining approved total ${limit}")
    # Distribute any explicitly approved headroom across the remaining takes. A price increase beyond it fails closed.
    outstanding = sum(
        usd(quote["rates"][s["id"]])
        for s in plan.shots
        for t in range(1, s.get("takes", 1) + 1)
        if job_for(state, s["id"], t) in (None, existing)
    )
    require(outstanding <= limit, "The remaining plan exceeds the approved total. Requote or reduce takes.")
    key = f"{sid}_t{take}"
    # A take marked submitting got no answer. Its saved key is sent again, so it can never be paid twice.
    job = existing or {"key": key, "shot": sid, "take": take, "kind": "video", "out": f"clips/{key}.mp4"}
    job.update(model=body["model"], request_sha=digest(body))
    if not existing:
        state["jobs"].append(job)
    ceiling = str(min(limit, rate * limit / outstanding).quantize(Decimal("0.000001"), rounding=ROUND_DOWN))
    log = video.JobLog(jobs, state)
    try:
        # Never silently drop audio, references or the canvas on a parameter error.
        video.submit(job, body, log, droppable=(), cap=ceiling)
    except api.APIError as exc:
        if job["status"] == "lost":
            log.note(job, charge=ceiling)
            sys.exit(f"{key}: {job['last_error']} It counts as spent. Increase takes for an approved replacement.")
        if job["status"] == "submitting":
            sys.exit(f"{key} not confirmed: {exc.message} Run this command again. Its saved key is never paid twice.")
        state["jobs"].remove(job)
        common.save_json(jobs, state)
        raise
    job.pop("request")  # the plan holds it
    log.note(job, charge=ceiling if job["charge_usd"] is None else str(job["charge_usd"]))
    print(f"Queued {key}. Charged so far ${cost(state)}. Run poll to collect.")


def edit_signature(plan, i, native):
    e = plan.timeline[i]
    return digest([e["source_in"], e["source_out"], e["dissolve"], native])


def choose(plan, state, jobs, specs, i, take, review):
    sid = plan.ids[i]
    job = job_for(state, sid, take)
    require(job and job["status"] == "done", f"{sid}: review a completed take")
    clip = plan.dir / job["out"]
    body, native = request_body(plan, state, specs, i)
    require(digest(body) == job["request_sha"], f"{sid}: take does not match these references, prompt or handoff")
    info = common.probe(clip)
    require(info["duration"] + 0.005 >= plan.timeline[i]["source_out"], f"{sid}: trim exceeds actual clip")
    require(info["has_audio"] or not native, f"{sid}: missing requested audio")
    state["selected"][sid] = {
        "take": take,
        "review": text(review),
        "sha": file_digest(clip),
        "edit": edit_signature(plan, i, native),
    }
    common.save_json(jobs, state)
    print(f"Selected {sid} take {take}. Check adjacent cuts again after any change.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for cmd in ("models", "check", "quote", "run", "poll", "select", "render"):
        p = sub.add_parser(cmd)
        if cmd != "models":
            p.add_argument("plan", type=Path)
        else:
            p.add_argument("--id", help="inspect all constraints on one video model")
        if cmd in ("models", "check"):
            p.add_argument("--public", action="store_true", help="use unfiltered public catalog")
            p.add_argument("--catalog", type=Path, help="saved GET /models?type=video JSON for offline checks")
        if cmd in ("run", "select"):
            p.add_argument("--shot", required=True)
            p.add_argument("--take", type=int, default=1)
        if cmd == "run":
            p.add_argument(
                "--approved-usd", required=True, help="approved ceiling for the entire plan, including past takes"
            )
        if cmd == "select":
            p.add_argument("--review", required=True, help="prompt, reference, sound and cut checks made on this take")
        if cmd == "poll":
            p.add_argument("--seconds", type=int, default=240)
    args = parser.parse_args()
    cmd = args.command
    if cmd == "models":
        return show_models(catalog(args.public, args.catalog), args.id)
    plan = Plan(args.plan)
    api.set_lane("standard")
    jobs = plan.log / "jobs.json"
    if cmd == "check":
        return preflight(plan, common.load_json(jobs, default={"jobs": []}), catalog(args.public, args.catalog), False)
    plan.log.mkdir(parents=True, exist_ok=True)
    lock = plan.log / "busy"
    try:
        lock.touch(exist_ok=False)
    except FileExistsError:
        sys.exit(f"Project busy. If interrupted, verify no other process is active before removing {lock}.")
    try:
        state = video.load_jobs(jobs, default={"jobs": [], "selected": {}})
        if cmd == "poll":
            require(any(j["status"] in video.PENDING for j in state["jobs"]), "No queued jobs to collect")
            sys.exit(video.poll(jobs, max_seconds=args.seconds))
        if cmd == "quote":
            return preflight(plan, state, catalog(), True)
        quote = common.load_json(plan.log / "quote.json")
        require(quote["fingerprint"] == plan.fingerprint(), "Plan or assets changed. Check and quote again.")
        if cmd == "run":
            run(plan, state, jobs, quote, plan.index(args.shot), args.take, args.approved_usd)
        elif cmd == "select":
            choose(plan, state, jobs, quote["specs"], plan.index(args.shot), args.take, args.review)
        elif cmd == "render":
            edit.render(plan, reviewed(plan, state, quote["specs"], len(plan.shots)), state["selected"])
    finally:
        lock.unlink()


if __name__ == "__main__":
    try:
        main()
    except api.APIError as e:
        if e.status == 401:
            sys.exit(str(e))
        sys.exit(
            f"Tokentide HTTP {e.status}, code {e.code}, parameter {e.param}, request {e.request_id}. "
            "Check the job state before retrying. No reference was dropped."
        )
    except (ValueError, KeyError, TypeError, OSError, InvalidOperation) as e:
        sys.exit(f"Check the plan and project files: {e}")
