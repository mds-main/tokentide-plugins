#!/usr/bin/env python3
"""Offline end-to-end self-test for Motion Graphics Studio against a local mock Tokentide server.

Verifies (no real API key, no network, $0 cost):
  1. auth.py exchange -> linked key file
  2. doctor.py -> validates Muse Image 2, Kling 4.5 Preview, Lyria 3 Pro, ElevenLabs SFX v2
  3. init_motion_project.py -> Remotion template + project.json with Kling 4.5 Preview & Muse Image 2 defaults
  4. extract_assets.py -> crops PNG from synthetic mockup via FFmpeg
  5. media_batch.py --dry-run & full run -> image generate/edit (Muse Image 2), video queue/retrieve/complete
     (Kling 4.5 Preview with start+end frame, asserting NO 'audio' or 'aspect_ratio' sent on I2V!), music & SFX
     Then the ways a batch is interrupted or repeated: nothing paid is paid twice, nothing runs without a price or over
     the project's budget, and every input image and the lane reach the API
  6. audio.py check-instrumental -> strips bracketed ASR tags like '[on-hold music]' cleanly
  7. qa_filmstrip.py -> filmstrip contact sheet & LUFS check on a synthetic 60 fps master
"""
from __future__ import annotations

import base64
import contextlib
import http.server
import io
import json
import os
import shutil
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
import common  # noqa: E402


def _make_sample_media(tmp: Path, ff: str) -> tuple[bytes, bytes, bytes, bytes]:
    png_p = tmp / "sample.png"
    jpg_p = tmp / "sample.jpg"
    mp4_p = tmp / "sample.mp4"
    mp3_p = tmp / "sample.mp3"
    subprocess.run([ff, "-y", "-f", "lavfi", "-i", "color=c=0x0a66c2:s=320x320", "-frames:v", "1", str(png_p)],
                   check=True, capture_output=True)
    subprocess.run([ff, "-y", "-f", "lavfi", "-i", "color=c=0x04122b:s=320x180:r=60:d=1.5",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=1.5",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(mp4_p)],
                   check=True, capture_output=True)
    subprocess.run([ff, "-y", "-f", "lavfi", "-i", "sine=frequency=520:duration=1.5",
                    "-c:a", "libmp3lame", str(mp3_p)],
                   check=True, capture_output=True)
    subprocess.run([ff, "-y", "-f", "lavfi", "-i", "testsrc2=s=640x640", "-frames:v", "1", str(jpg_p)],
                   check=True, capture_output=True)
    return png_p.read_bytes(), mp4_p.read_bytes(), mp3_p.read_bytes(), jpg_p.read_bytes()


def start_mock(png_bytes: bytes, mp4_bytes: bytes, mp3_bytes: bytes, jpg_bytes: bytes):
    """The mock API. `st` is what the tests set and read: accepted keys, the next queue requests' faults ("drop" = the
    connection fails before Tokentide has the request, "cut" = accepted but the answer is lost), jobs that never end."""
    recorded: list[dict] = []
    jobs: dict[str, dict] = {}
    st = {"keys": set(), "faults": [], "jpeg": False, "slow": False, "unpriced": False, "jobs": jobs}
    b64_png = base64.b64encode(png_bytes).decode()

    catalog = {
        "image": [{"id": "muse-image-2", "type": "image", "model_spec": {"pricing": {"resolutions": {"1K": {"usd": 0.02}, "2K": {"usd": 0.02}}}}}],
        "inpaint": [{"id": "muse-image-2-edit", "type": "inpaint", "model_spec": {"pricing": {"resolutions": {"1K": {"usd": 0.02}, "2K": {"usd": 0.02}}}}}],
        "video": [
            {"id": "kling-v4-5-preview-image-to-video", "type": "video", "model_spec": {"constraints": {"aspect_ratios": [], "resolutions": ["480p", "1080p"], "durations": ["3s", "5s", "8s"], "audio": True, "audio_configurable": False}}},
            {"id": "kling-v4-5-preview-text-to-video", "type": "video", "model_spec": {"constraints": {"aspect_ratios": ["16:9", "9:16", "1:1"], "resolutions": ["480p", "1080p"], "durations": ["3s", "5s", "8s"], "audio": True, "audio_configurable": False}}},
        ],
        "music": [
            {"id": "lyria-3-pro", "type": "music", "model_spec": {"pricing": {"generation": {"usd": 0.10}}}},
            {"id": "elevenlabs-sound-effects-v2", "type": "music", "model_spec": {"pricing": {"per_second": {"usd": 0.005}}}},
        ],
        "asr": [{"id": "elevenlabs/scribe-v2", "type": "asr"}],
    }

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, code: int, body: bytes, ctype: str = "application/json", headers: dict | None = None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _queue(self, kind: str, body: dict, list_usd: str):
            """Like Tokentide: an accepted request holds its Idempotency-Key (then 409, never a replay) and is charged
            even when its answer is lost; one that never arrived leaves the key free."""
            fault = st["faults"].pop(0) if st["faults"] else None
            key = self.headers.get("Idempotency-Key")
            if fault != "drop":
                if key in st["keys"]:
                    return self._send(409, json.dumps({"error": {"code": "duplicate_request", "type": "tokentide_error",
                                                                 "message": "Results are never replayed."}}).encode())
                st["keys"].add(key)
                qid = f"q-{kind}-{len(jobs) + 1}"
                jobs[qid] = {"kind": kind, "polls": 0}
            if fault:
                self.close_connection = True
                with contextlib.suppress(OSError):
                    self.connection.shutdown(socket.SHUT_RDWR)
                return None
            return self._send(200, json.dumps({"model": body["model"], "queue_id": qid, "status": "QUEUED"}).encode(),
                              headers={"X-Tokentide-Charge-USD": f"{float(list_usd) * 0.72:.6f}",
                                       "X-Tokentide-List-Cost-USD": list_usd})

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            qs = self.path.split("?", 1)[1] if "?" in self.path else ""
            if path == "/manifest.json":
                self._send(200, json.dumps({"name": "tokentide", "version": "1.7.0"}).encode())
            elif path == "/v1/market":
                self._send(200, json.dumps({"epoch": {"id": "2026-12-17"}, "standard": {"multiplier": "0.72", "savings_pct": 28.0}, "lowtide": {"open": True, "multiplier": "0.50", "savings_pct": 50.0}}).encode())
            elif path == "/v1/account":
                self._send(200, json.dumps({"tier": "new", "spendable_usd": "10.00", "free_use": False, "limits": {"image_requests_per_minute": 60}}).encode())
            elif path == "/v1/models":
                kind = "image"
                for part in qs.split("&"):
                    if part.startswith("type="):
                        kind = part.split("=", 1)[1]
                self._send(200, json.dumps({"data": catalog.get(kind, [])}).encode())
            elif path == "/v1/models/pareto":
                if not st.get("serve_pareto"):
                    self._send(404, b'{"error":{"message":"pareto disabled"}}')
                    return
                cat = "image"
                for part in qs.split("&"):
                    if part.startswith("category="):
                        cat = part.split("=", 1)[1]
                pareto_data = {
                    "image": [
                        {"id": "muse-image-2", "quality_score": 1196.0, "is_pareto": True, "pricing": {"standard_unit_usd": "0.015"}},
                        {"id": "gpt-image-2-6-sunburst", "quality_score": 1256.0, "is_pareto": True, "pricing": {"standard_unit_usd": "0.069"}},
                    ],
                    "image_edit": [
                        {"id": "mai-image-2-7-flash-edit", "quality_score": 1180.0, "is_pareto": True, "specs": {"max_input_images": 10}, "pricing": {"standard_unit_usd": "0.015"}},
                        {"id": "gpt-image-2-5-sunburst-edit", "quality_score": 1215.0, "is_pareto": True, "specs": {"max_input_images": 16}, "pricing": {"standard_unit_usd": "0.062"}},
                    ],
                    "video_i2v": [
                        {"id": "muse-video-2-image-to-video", "quality_score": 1183.0, "is_pareto": True, "specs": {"resolutions": ["720p"]}, "pricing": {"standard_unit_usd": "0.193"}},
                        {"id": "kling-v4-5-preview-image-to-video", "quality_score": 1194.0, "is_pareto": True, "specs": {"resolutions": ["480p", "1080p"]}, "pricing": {"standard_unit_usd": "0.873"}},
                        {"id": "future-video-5-image-to-video", "quality_score": 1260.0, "is_pareto": True, "specs": {"resolutions": ["720p", "1080p", "4k"]}, "pricing": {"standard_unit_usd": "1.100"}},
                    ],
                    "video_t2v": [
                        {"id": "future-video-5-text-to-video", "quality_score": 1255.0, "is_pareto": True, "pricing": {"standard_unit_usd": "1.100"}},
                    ],
                    "music": [
                        {"id": "lyria-3-pro", "quality_score": 1064.0, "is_pareto": True, "pricing": {"standard_unit_usd": "0.077"}},
                    ],
                    "tts": [
                        {"id": "elevenlabs-tts-v4-turbo", "quality_score": 1347.0, "is_pareto": True, "pricing": {"standard_unit_usd": "35.50"}},
                    ],
                }
                self._send(200, json.dumps({"object": "pareto_frontier", "category": cat, "data": pareto_data.get(cat, [])}).encode())
            else:
                self._send(404, b'{"error":{"message":"not found"}}')

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or "0")
            raw = self.rfile.read(length)
            path = self.path.split("?", 1)[0]
            body = {}
            if (self.headers.get("Content-Type") or "").startswith("application/json") and raw:
                body = json.loads(raw.decode("utf-8"))
            recorded.append({"path": path, "body": body, "headers": dict(self.headers)})

            if path == "/api/plugin/exchange":
                self._send(200, json.dumps({"object": "plugin_key", "key": "tt_live_mockkey_1234567890abcd", "masked": "tt_live_…abcd", "privacy_mode": "all", "daily_cap_usd": "25.00"}).encode())
            elif path in ("/v1/image/generate", "/v1/image/edit", "/v1/image/multi-edit"):
                img = base64.b64encode(jpg_bytes).decode() if st["jpeg"] else b64_png
                self._send(200, json.dumps({"images": [img]}).encode(), headers={"X-Tokentide-Charge-USD": "0.0144", "X-Tokentide-List-Cost-USD": "0.02"})
            elif path == "/v1/video/quote":
                lp = "0.31" if body.get("resolution") == "480p" else "1.23"
                if st["unpriced"]:
                    return self._send(200, b'{"quote": null}')
                self._send(200, json.dumps({"quote": float(lp) * 0.72, "tokentide": {"list_cost_usd": lp, "charge_usd": f"{float(lp)*0.72:.4f}", "multiplier": "0.72", "queue_open": True}}).encode())
            elif path == "/v1/video/queue":
                # Assert Kling 4.5 Preview I2V never receives 'audio' or 'aspect_ratio'
                if body.get("model") == "kling-v4-5-preview-image-to-video":
                    assert "audio" not in body, "kling-v4-5-preview-image-to-video must not receive 'audio'"
                    assert "aspect_ratio" not in body, "kling-v4-5-preview-image-to-video must not receive 'aspect_ratio'"
                self._queue("vid", body, "0.31" if body.get("resolution") == "480p" else "1.23")
            elif path == "/v1/video/retrieve":
                j = jobs[body["queue_id"]]
                j["polls"] += 1
                if j["polls"] == 1:
                    self._send(200, json.dumps({"status": "PROCESSING"}).encode())
                else:
                    self._send(200, mp4_bytes, ctype="video/mp4")
            elif path == "/v1/video/complete":
                self._send(200, json.dumps({"completed": True}).encode())
            elif path == "/v1/audio/quote":
                lp = "0.10" if "lyria" in str(body.get("model")) else "0.01"
                self._send(200, json.dumps({"quote": float(lp) * 0.72, "tokentide": {"list_cost_usd": lp, "charge_usd": f"{float(lp)*0.72:.4f}", "multiplier": "0.72", "queue_open": True}}).encode())
            elif path == "/v1/audio/queue":
                self._queue("aud", body, "0.10" if "lyria" in str(body.get("model")) else "0.01")
            elif path == "/v1/audio/retrieve":
                if st["slow"]:
                    return self._send(200, json.dumps({"status": "PROCESSING"}).encode())
                self._send(200, mp3_bytes, ctype="audio/mpeg")
            elif path == "/v1/audio/complete":
                self._send(200, json.dumps({"completed": True}).encode())
            elif path == "/v1/audio/transcriptions":
                self._send(200, json.dumps({"text": "[on-hold music] (instrumental)"}).encode())
            else:
                self._send(404, b'{"error":{"message":"unknown mock route"}}')

    srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
    srv.daemon_threads = True
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, port, recorded, st


def check_batches(env: dict, tmp: Path, recorded: list, st: dict, jpg_bytes: bytes):
    """media_batch.py stopped, cut off or repeated."""
    import media_batch
    import video

    def project(name: str, plan: dict, **meta) -> Path:
        root = tmp / name
        (root / "logs").mkdir(parents=True)
        common.save_json(root / "project.json", {"title": name, **meta})
        common.save_json(root / "media_plan.json", plan)
        for x in "abc":
            (root / f"{x}.jpg").write_bytes(jpg_bytes)
        return root

    def batch(root: Path, *args, waits=(), runner=subprocess.run):
        """Run media_batch.py in this process without its waits. Returns (exit code, output, paid requests)."""
        out, sleep, before = io.StringIO(), time.sleep, len(recorded)
        argv = ["media_batch.py", "--project", str(root), "--plan", str(root / "media_plan.json"), *args]
        with patch.dict(os.environ, env, clear=True), patch.object(sys, "argv", argv), \
                patch.object(time, "sleep", lambda s: sleep(min(s, 0.02))), \
                patch.object(video, "DUPLICATE_WAITS", waits), patch.object(media_batch.subprocess, "run", runner), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                media_batch.main()
                code = 0
            except SystemExit as e:
                code = e.code or 0
            except (RuntimeError, media_batch.api.APIError) as e:
                code = 1
                print(e)
        paid = [r for r in recorded[before:] if r["path"].endswith("/queue") or r["path"].startswith("/v1/image/")]
        return code, out.getvalue(), paid

    clip = {"name": "clip", "image": "a.jpg", "duration": "5s", "resolution": "480p", "prompt": "x", "out": "v/clip.mp4"}

    # Images: every input is sent, the lane reaches the API, and a file saved in another format is neither paid again
    # nor missing for the video made from it.
    root = project("formats", {
        "images": [{"name": "mix", "mode": "multi-edit", "images": ["a.jpg", "b.jpg", "c.jpg"], "prompt": "x", "out": "i/mix.png"}],
        "videos": [{**clip, "image": "i/mix.png"}]})
    st["jpeg"] = True
    code, out, paid = batch(root, "--lane", "lowtide")
    assert code == 0 and len(paid) == 2, (code, out, len(paid))
    assert len(paid[0]["body"]["images"]) == 3, f"multi-edit sent {len(paid[0]['body']['images'])} of 3 images"
    assert all({k.lower(): v for k, v in r["headers"].items()}.get("x-tokentide-lane") == "lowtide" for r in paid), paid[0]["headers"]
    assert (root / "i/mix.jpg").exists() and not (root / "i/mix.png").exists()
    code, out, paid = batch(root)
    assert code == 0 and not paid and "Still to pay: 0" in out, (code, out, paid)
    st["jpeg"] = False
    videos = [e for e in common.ledger_entries(root) if e["kind"] == "video"]
    assert [round(e["usd"], 4) for e in videos] == [0.2232], f"the ledger misses the video: {videos}"
    print("[PASS] 5a. media_batch.py: all inputs, lane, other image formats, ledger")

    # Prices: the server-side cap follows the quote; nothing runs without a price or over the project's budget.
    cap = float({k.lower(): v for k, v in recorded[[r["path"] for r in recorded].index("/v1/video/queue")]["headers"].items()}
                ["x-tokentide-max-cost-usd"])
    assert cap <= 1.23 * 0.72 * 1.1 + 0.01, f"video cap ${cap} for a ${1.23 * 0.72:.2f} quote"
    root = project("budget", {"videos": [clip]}, budget_usd=0.1)
    code, out, paid = batch(root)
    assert code == 3 and not paid and "project budget" in out, (code, out, paid)
    root = project("unpriced", {"images": [{"name": "odd", "model": "unknown-image", "prompt": "x", "out": "i/odd"}], "videos": [clip]})
    st["unpriced"] = True
    code, out, paid = batch(root, "--dry-run")
    assert code == 0 and out.count("no price available") == 2 and "2 item(s) without a price" in out, (code, out)
    code, out, paid = batch(root)
    assert code == 1 and not paid and "No price for odd, clip" in out, (code, out, paid)
    st["unpriced"] = False
    print("[PASS] 5b. media_batch.py: cap from the quote, project budget, no unpriced item")

    # Videos: a request that never arrived is sent again with its key; one whose answer was lost isn't bought again
    # until --retry-lost says so; a failed one is tried again.
    root = project("network", {"videos": [clip]})
    st["faults"] = ["drop"] * 6
    code, out, paid = batch(root)
    assert code == 0 and len({r["headers"]["Idempotency-Key"] for r in paid}) == 1, (code, out, len(paid))
    root = project("lost", {"videos": [clip]})
    st["faults"] = ["cut"]
    before = len(st["jobs"])
    for _ in range(2):
        code, out, paid = batch(root)
        assert code == 1 and "clip (lost)" in out and len(st["jobs"]) == before + 1, (code, out, len(st["jobs"]) - before)
    code, out, paid = batch(root, "--retry-lost")
    assert code == 0 and len(st["jobs"]) == before + 2, (code, out)

    # P/logs/media_jobs.json of plugin 1.8.0: its running job is collected, its failed one tried again.
    root = project("older", {"videos": [clip, {**clip, "name": "bad", "out": "v/bad.mp4"}]})
    st["jobs"]["q-old"] = {"kind": "video", "polls": 0}
    common.save_json(root / "logs/media_jobs.json", {
        "clip": {"status": "in_progress", "model": "m", "queue_id": "q-old", "file": str(root / "v/clip.mp4")},
        "bad": {"status": "failed", "error": "HTTP 503 capacity_unavailable: Sold out."}})
    code, out, paid = batch(root)
    assert code == 0 and len(paid) == 1 and (root / "v/clip.mp4").exists() and (root / "v/bad.mp4").exists(), (code, out, len(paid))
    print("[PASS] 5c. media_batch.py: lost answers, failed jobs and an older jobs file")

    # Audio: a track that outlasts audio.py's wait is collected, not failed and paid again; a lost one needs --retry-lost.
    score = {"name": "score", "kind": "music", "prompt": "x", "out": "s/score.wav"}  # delivered as score.mp3
    root = project("audio", {"audio": [score]})
    calls = []

    def runner(cmd, **kw):  # the first wait ends while the track is still being made
        calls.append(cmd)
        st["slow"] = len(calls) == 1
        return subprocess_run([*cmd, *(["--poll-seconds", "0"] if st["slow"] else [])], **kw)

    subprocess_run = subprocess.run
    code, out, paid = batch(root, runner=runner)
    assert code == 0 and len(calls) == 2 and len(paid) == 1 and (root / "s/score.mp3").exists(), (code, out, len(calls), len(paid))
    code, out, paid = batch(root)
    assert code == 0 and not paid, (code, out, len(paid))
    # A usage error also exits 2: reported at once, also while the item's job is pending.
    jobs = root / "logs/audio_jobs.json"
    data = common.load_json(jobs)
    data["jobs"][0].update(status="processing")
    (root / "s/score.mp3").rename(root / "s/kept")
    common.save_json(jobs, data)
    common.save_json(root / "media_plan.json", {"audio": [{**score, "duration_seconds": "long"}]})
    calls.clear()

    def once(cmd, **kw):
        calls.append(cmd)
        assert len(calls) < 3, "a usage error is retried forever"
        return subprocess_run(cmd, **kw)

    code, out, paid = batch(root, runner=once)
    assert code == 1 and len(calls) == 1 and "invalid float value: 'long'" in out and not paid, (code, out, len(calls))
    common.save_json(root / "media_plan.json", {"audio": [score]})
    (root / "s/kept").rename(root / "s/score.mp3")
    data["jobs"][0].update(status="lost")
    (root / "s/score.mp3").unlink()
    common.save_json(jobs, data)
    code, out, paid = batch(root)
    assert code == 1 and not paid and "score (lost)" in out, (code, out, len(paid))
    code, out, paid = batch(root, "--retry-lost")
    assert code == 0 and len(paid) == 1, (code, out, len(paid))
    print("[PASS] 5d. media_batch.py: long, delivered-in-another-format and lost audio")


def main():
    ff = common.require_ffmpeg()
    with tempfile.TemporaryDirectory(prefix="mg_selftest_") as td:
        tmp = Path(td)
        png_bytes, mp4_bytes, mp3_bytes, jpg_bytes = _make_sample_media(tmp, ff)
        srv, port, recorded, st = start_mock(png_bytes, mp4_bytes, mp3_bytes, jpg_bytes)
        try:
            env = {
                **os.environ,
                "TOKENTIDE_BASE_URL": f"http://127.0.0.1:{port}/v1",
                "TOKENTIDE_PLUGIN_MANIFEST_URL": f"http://127.0.0.1:{port}/manifest.json",
                "TOKENTIDE_API_KEY": "",
                "XDG_CONFIG_HOME": str(tmp / "xdg"),
                "TOKENTIDE_IMAGE_RPM": "120",
            }
            env.pop("TOKENTIDE_API_KEY", None)

            def run(cmd):
                r = subprocess.run(cmd, env=env, capture_output=True, text=True)
                if r.returncode != 0:
                    raise AssertionError(f"Command failed: {cmd}\nSTDOUT:\n{r.stdout}\nSTDERR:\n{r.stderr}")
                return r.stdout

            # 1. Link key via auth.py exchange
            run([sys.executable, str(SCRIPTS / "auth.py"), "exchange", "--code", "ttlink_mock123"])
            print("[PASS] 1. auth.py exchange")

            # 2. doctor.py
            doc_out = run([sys.executable, str(SCRIPTS / "doctor.py")])
            assert "All 6 default Motion Graphics models available" in doc_out, doc_out
            print("[PASS] 2. doctor.py")

            # 3. init_motion_project.py (fallback when Pareto unavailable + live Pareto when available)
            proj = tmp / "demo-project"
            run([sys.executable, str(SCRIPTS / "init_motion_project.py"), "Self Test Reel", "--dir", str(proj), "--tier", "pro"])
            meta = json.loads((proj / "project.json").read_text())
            assert meta["models"]["image"] == "muse-image-2"
            assert meta["models"]["edit"] == "muse-image-2-edit"
            assert meta["models"]["video"] == "kling-v4-5-preview-image-to-video"
            assert meta["models_source"] == "fallback"
            st["serve_pareto"] = True
            try:
                pproj = tmp / "pareto-max-project"
                run([sys.executable, str(SCRIPTS / "init_motion_project.py"), "Pareto Max Reel", "--dir", str(pproj),
                     "--tier", "max", "--voice-locale", "es-ES"])
                pmeta = json.loads((pproj / "project.json").read_text())
                assert pmeta["models_source"] == "pareto", pmeta
                assert pmeta["models"]["image"] == "gpt-image-2-6-sunburst", pmeta
                assert pmeta["models"]["edit"] == "gpt-image-2-5-sunburst-edit", pmeta
                assert pmeta["models"]["video"] == "future-video-5-image-to-video", pmeta
                assert pmeta["models"]["t2v"] == "future-video-5-text-to-video", pmeta
                assert pmeta["voice_locale"] == "es-ES", pmeta
            finally:
                st["serve_pareto"] = False
            print("[PASS] 3. init_motion_project.py (fallback + live Pareto >=1080p selection + voice_locale)")

            # 4. extract_assets.py
            (proj / "assets/mockups/mock.png").write_bytes(png_bytes)
            crop_plan = proj / "assets_plan.json"
            crop_plan.write_text(json.dumps({"crops": [{"name": "crop1", "source": "assets/mockups/mock.png", "box": [0.1, 0.1, 0.8, 0.8], "out": "assets/crops/c1.png"}]}))
            run([sys.executable, str(SCRIPTS / "extract_assets.py"), "--project", str(proj), "--plan", str(crop_plan)])
            assert (proj / "assets/crops/c1.png").exists()
            print("[PASS] 4. extract_assets.py")

            # 5. media_batch.py --dry-run + execute
            mplan = proj / "media_plan.json"
            mplan.write_text(json.dumps({
                "images": [
                    {"name": "bg", "mode": "generate", "prompt": "navy bg", "out": "assets/images/bg"},
                    {"name": "p1", "mode": "edit", "image": "assets/crops/c1.png", "prompt": "clean", "out": "assets/images/p1"},
                ],
                "videos": [
                    {"name": "bg_loop", "image": "assets/images/bg.png", "end_image": "assets/images/bg.png", "duration": "5s", "resolution": "1080p", "prompt": "seamless loop", "out": "assets/videos/bg_loop.mp4"},
                    {"name": "card1", "image": "assets/images/p1.png", "duration": "5s", "resolution": "480p", "prompt": "subtle motion", "out": "assets/videos/card1.mp4"},
                ],
                "audio": [
                    {"name": "score", "kind": "music", "prompt": "corporate instrumental", "out": "assets/audio/score.mp3"},
                    {"name": "ping", "kind": "sfx", "duration_seconds": 2, "prompt": "glass chime", "out": "assets/audio/ping.mp3"},
                ],
            }))
            dry = run([sys.executable, str(SCRIPTS / "media_batch.py"), "--project", str(proj), "--plan", str(mplan), "--dry-run"])
            assert "Tokentide Live Quote (6 items)" in dry, dry
            run([sys.executable, str(SCRIPTS / "media_batch.py"), "--project", str(proj), "--plan", str(mplan)])
            for rel in ("assets/images/bg.png", "assets/images/p1.png", "assets/videos/bg_loop.mp4", "assets/videos/card1.mp4", "assets/audio/score.mp3", "assets/audio/ping.mp3"):
                assert (proj / rel).exists(), f"missing {rel}"
            # Verify end_image_url was sent for seamless start==end loop
            vqueues = [r["body"] for r in recorded if r["path"] == "/v1/video/queue"]
            assert any("end_image_url" in b for b in vqueues), "end_image_url missing on start==end loop"
            print("[PASS] 5. media_batch.py (--dry-run + Muse Image 2 + Kling 4.5 Preview start==end + Lyria/SFX)")

            check_batches(env, tmp, recorded, st, jpg_bytes)

            # 6. audio.py check-instrumental ignores bracketed ASR tags
            chk = run([sys.executable, str(SCRIPTS / "audio.py"), "check-instrumental", "--file", str(proj / "assets/audio/score.mp3")])
            assert "PASS" in chk, chk
            print("[PASS] 6. audio.py check-instrumental")

            # 7. qa_filmstrip.py
            (proj / "renders/master_clean_no_text.mp4").write_bytes(mp4_bytes)
            (proj / "renders/master_preview_with_text.mp4").write_bytes(mp4_bytes)
            qa_out = run([sys.executable, str(SCRIPTS / "qa_filmstrip.py"), "--project", str(proj)])
            assert (proj / "qa/clean_filmstrip.jpg").exists() and (proj / "qa/preview_filmstrip.jpg").exists(), qa_out
            print("[PASS] 7. qa_filmstrip.py")

            print("\nALL 7 MOTION-GRAPHICS SELF-TESTS PASSED!")
        finally:
            srv.shutdown()


if __name__ == "__main__":
    main()
