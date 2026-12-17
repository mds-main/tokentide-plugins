#!/usr/bin/env python3
"""Offline end-to-end self-test for Motion Graphics Studio against a local mock Tokentide server.

Verifies (no real API key, no network, $0 cost):
  1. auth.py exchange -> linked key file
  2. doctor.py -> validates Muse Image 2, Kling 4.5 Preview, Lyria 3 Pro, ElevenLabs SFX v2
  3. init_motion_project.py -> Remotion template + project.json with Kling 4.5 Preview & Muse Image 2 defaults
  4. extract_assets.py -> crops PNG from synthetic mockup via FFmpeg
  5. media_batch.py --dry-run & full run -> image generate/edit (Muse Image 2), video queue/retrieve/complete
     (Kling 4.5 Preview with start+end frame, asserting NO 'audio' or 'aspect_ratio' sent on I2V!), music & SFX
  6. audio.py check-instrumental -> strips bracketed ASR tags like '[on-hold music]' cleanly
  7. qa_filmstrip.py -> filmstrip contact sheet & LUFS check on a synthetic 60 fps master
"""
from __future__ import annotations

import base64
import http.server
import json
import os
import shutil
import socketserver
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
import common  # noqa: E402


def _make_sample_media(tmp: Path, ff: str) -> tuple[bytes, bytes, bytes]:
    png_p = tmp / "sample.png"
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
    return png_p.read_bytes(), mp4_p.read_bytes(), mp3_p.read_bytes()


def start_mock(png_bytes: bytes, mp4_bytes: bytes, mp3_bytes: bytes):
    recorded: list[dict] = []
    jobs: dict[str, dict] = {}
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
            else:
                self._send(404, b'{"error":{"message":"not found"}}')

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or "0")
            raw = self.rfile.read(length)
            path = self.path.split("?", 1)[0]
            body = {}
            if (self.headers.get("Content-Type") or "").startswith("application/json") and raw:
                body = json.loads(raw.decode("utf-8"))
            recorded.append({"path": path, "body": body})

            if path == "/api/plugin/exchange":
                self._send(200, json.dumps({"object": "plugin_key", "key": "tt_live_mockkey_1234567890abcd", "masked": "tt_live_…abcd", "privacy_mode": "all", "daily_cap_usd": "25.00"}).encode())
            elif path in ("/v1/image/generate", "/v1/image/edit", "/v1/image/multi-edit"):
                self._send(200, json.dumps({"images": [b64_png]}).encode(), headers={"X-Tokentide-Charge-USD": "0.0144", "X-Tokentide-List-Cost-USD": "0.02"})
            elif path == "/v1/video/quote":
                lp = "0.31" if body.get("resolution") == "480p" else "1.23"
                self._send(200, json.dumps({"quote": float(lp) * 0.72, "tokentide": {"list_cost_usd": lp, "charge_usd": f"{float(lp)*0.72:.4f}", "multiplier": "0.72", "queue_open": True}}).encode())
            elif path == "/v1/video/queue":
                # Assert Kling 4.5 Preview I2V never receives 'audio' or 'aspect_ratio'
                if body.get("model") == "kling-v4-5-preview-image-to-video":
                    assert "audio" not in body, "kling-v4-5-preview-image-to-video must not receive 'audio'"
                    assert "aspect_ratio" not in body, "kling-v4-5-preview-image-to-video must not receive 'aspect_ratio'"
                qid = f"q-vid-{len(jobs)+1}"
                jobs[qid] = {"kind": "video", "polls": 0}
                self._send(200, json.dumps({"model": body["model"], "queue_id": qid, "status": "QUEUED"}).encode())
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
                qid = f"q-aud-{len(jobs)+1}"
                jobs[qid] = {"kind": "audio", "polls": 0}
                self._send(200, json.dumps({"model": body["model"], "queue_id": qid, "status": "QUEUED"}).encode())
            elif path == "/v1/audio/retrieve":
                self._send(200, mp3_bytes, ctype="audio/mpeg")
            elif path == "/v1/audio/complete":
                self._send(200, json.dumps({"completed": True}).encode())
            elif path == "/v1/audio/transcriptions":
                self._send(200, json.dumps({"text": "[on-hold music] (instrumental)"}).encode())
            else:
                self._send(404, b'{"error":{"message":"unknown mock route"}}')

    srv = socketserver.TCPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, port, recorded


def main():
    ff = common.require_ffmpeg()
    with tempfile.TemporaryDirectory(prefix="mg_selftest_") as td:
        tmp = Path(td)
        png_bytes, mp4_bytes, mp3_bytes = _make_sample_media(tmp, ff)
        srv, port, recorded = start_mock(png_bytes, mp4_bytes, mp3_bytes)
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

            # 3. init_motion_project.py
            proj = tmp / "demo-project"
            run([sys.executable, str(SCRIPTS / "init_motion_project.py"), "Self Test Reel", "--dir", str(proj), "--tier", "pro"])
            meta = json.loads((proj / "project.json").read_text())
            assert meta["models"]["image"] == "muse-image-2"
            assert meta["models"]["edit"] == "muse-image-2-edit"
            assert meta["models"]["video"] == "kling-v4-5-preview-image-to-video"
            print("[PASS] 3. init_motion_project.py (Muse Image 2 + Kling 4.5 Preview defaults)")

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
