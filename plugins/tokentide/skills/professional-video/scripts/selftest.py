#!/usr/bin/env python3
"""End-to-end self-test against a local mock of the Tokentide API (no key, no network, no cost).

The mock reproduces Tokentide's documented behaviour: /v1 paths (+ /api/v1 alias), Bearer tt_ keys,
OpenAI-style error envelope, charge headers, a 4.5 MB body limit, Retry-After 429s, video jobs with no
download URL (file returned by retrieve, deleted after delivery unless delete_media_on_completion=false),
/complete taking only queue_id, queued music/SFX, /account, /market, /status, quotes that reject values a
model doesn't list (naming the parameter and the accepted values), and the plugin sign-in endpoints
(/api/plugin/*: link-code exchange, device flow, rotate, revoke) with keys grouped under a connection, so
revoking the connection ends the scripts key. A queue request is checked before its Idempotency-Key: a refused one
leaves the key free, an accepted one holds it (then 409, never a replay), even when its answer is lost. The run starts with no key at all and links one the way an
agent does (`link_local_scripts` → `auth.py exchange`), in a throwaway config folder.

  selftest.py [--keep] [--workdir DIR]
"""
from __future__ import annotations

import argparse
import base64
import contextlib
import datetime as _dt
import hashlib
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402

MEDIA = {}
STATE = {"jobs": {}, "queue_calls": 0, "image_calls": 0, "idem": set(), "spent": 0.0,
         # Sign-in: link codes the connector minted, live keys (key -> its connection), revoked connections,
         # device-flow requests.
         "codes": {}, "keys": {}, "revoked_connections": set(), "devices": {},
         # Large Payload Lane mock slots, blobs, and captured image/audio requests.
         "uploads": {}, "blobs": {}, "lpl_used": [], "lpl_disabled": False, "image_bodies": [], "audio_bodies": [],
         # What the next queue requests meet: "drop" (the connection fails before Tokentide has the request), "cut"
         # (accepted, the answer is lost) or "hold" (accepted, no answer until `release` is set); None = answered.
         "queue_faults": [], "release": threading.Event(), "keys_sent": [], "refused_field": None,
         "retrieve_down": False, "quote": None}


def mint_link_code(connection="conn_1") -> str:
    """What the connector's link_local_scripts tool does: a single-use code bound to the connection."""
    code = "ttlink_" + uuid.uuid4().hex
    STATE["codes"][code] = {"connection": connection, "exp": time.time() + 300}
    return code


def issue_key(connection, origin, machine) -> dict:
    """A key for one installation (its id, or the hostname when the script sent none); its earlier key ends."""
    key = "tt_test_" + uuid.uuid4().hex + uuid.uuid4().hex[:8]
    row = {"connection": connection, "origin": origin, "machine": machine}
    for k in [k for k, v in STATE["keys"].items() if v == row]:
        del STATE["keys"][k]
    STATE["keys"][key] = row
    return {"object": "plugin_key", "key": key, "key_id": uuid.uuid4().hex[:12], "masked": "tt_test_…" + key[-4:],
            "name": "Local scripts (plugin) · Claude Code · selftest", "privacy_mode": "all", "daily_cap_usd": "40",
            "origin": origin}


def revoke_connection(connection="conn_1") -> None:
    """Revoking the connector's key in the dashboard revokes the scripts keys linked through it."""
    STATE["revoked_connections"].add(connection)
    for k in [k for k, v in STATE["keys"].items() if v["connection"] == connection]:
        del STATE["keys"][k]


def reconnect(connection="conn_1") -> None:
    STATE["revoked_connections"].discard(connection)
MULT = {"standard": "0.709522", "lowtide": "0.496665"}


def _ts(d):
    return int(_dt.datetime.fromisoformat(d + "T00:00:00+00:00").timestamp())


def _tt(privacy):
    return {"privacy_tier": privacy, "epoch": _dt.date.today().isoformat(), "price_locked_until": None,
            "standard": {"multiplier": MULT["standard"], "input_per_1m": None, "output_per_1m": None, "per_unit": None, "unit": None},
            "lowtide": {"multiplier": MULT["lowtide"], "open": True, "eligible": True}}


def _vid(mid, created, durs, res, audio=True, audio_configurable=True, end=False, privacy="anonymized", aspects=("9:16", "16:9", "1:1"), name=None):
    return {"id": mid, "type": "video", "created": _ts(created), "tokentide": _tt(privacy),
            "model_spec": {"name": name or mid, "privacy": privacy,
                           "constraints": {"durations": list(durs), "resolutions": list(res),
                                           "aspect_ratios": list(aspects), "promptCharacterLimit": 4096,
                                           "audio": audio, "audio_configurable": audio_configurable},
                           "capabilities": {"supportsAudioConfig": audio and audio_configurable, "supportsEndImage": end}}}


def _img(mid, created, pricing, inputs=None, privacy="anonymized", name=None):
    caps = {"maxInputImages": inputs} if inputs else {}
    # Like Tokentide's catalog: edit / multi-edit models are Venice type "inpaint", generators "image".
    return {"id": mid, "type": "inpaint" if "edit" in mid else "image", "created": _ts(created), "tokentide": _tt(privacy),
            "model_spec": {"name": name or mid, "privacy": privacy, "pricing": pricing, "capabilities": caps}}


QUOTE_FIELDS = {
    "video": {"model", "duration", "aspect_ratio", "resolution", "upscale_factor", "enhancement_model", "target_fps",
              "slowdown_factor", "audio", "video_url"},
    "audio": {"model", "duration_seconds", "character_count"},
}

_RECENT_DATE = (_dt.date.today() - _dt.timedelta(days=5)).isoformat()

MODELS = [
    _vid("kling-v4-5-preview-image-to-video", _RECENT_DATE, [f"{i}s" for i in range(3, 46)], ["480p", "1080p"],
         audio=True, audio_configurable=False, end=True, aspects=(), name="Kling 4.5 Preview"),
    _vid("muse-video-2-image-to-video", _RECENT_DATE, [f"{i}s" for i in range(4, 31)], ["720p"],
         audio=True, audio_configurable=False, end=False, name="Muse Video 2"),
    _vid("muse-video-2-reference-to-video", _RECENT_DATE, [f"{i}s" for i in range(4, 31)], ["720p"],
         audio=True, audio_configurable=False, end=False, name="Muse Video 2 R2V"),
    _vid("seedance-2-6-flash-image-to-video-basic", _RECENT_DATE, [f"{i}s" for i in range(4, 31)], ["720p", "1080p"],
         audio=True, audio_configurable=True, end=True, aspects=(), name="Seedance 2.6 Flash"),
    _vid("veo3.1-full-image-to-video", "2025-10-15", ["4s", "6s", "8s"], ["720p", "1080p", "4k"], name="Veo 3.1 Full Quality"),
    _vid("kling-v3-pro-image-to-video", "2026-02-05", ["5s", "10s", "15s"], ["720p", "1080p"], end=True, name="Kling V3 Pro"),
    _vid("kling-v3-standard-image-to-video", "2026-02-05", ["5s", "10s", "15s"], ["720p", "1080p"], end=True,
         name="Kling V3 Standard"),
    _vid("seedance-2-5-flash-image-to-video-basic", "2026-10-15", [f"{i}s" for i in range(4, 31)], ["480p", "720p"],
         end=True, name="Seedance 2.5 Flash"),
    _vid("seedance-2-5-flash-reference-to-video-basic", "2026-10-15", [f"{i}s" for i in range(4, 31)], ["480p", "720p"],
         end=True, name="Seedance 2.5 Flash R2V"),
    _vid("seedance-2-5-image-to-video-basic", "2026-09-10", [f"{i}s" for i in range(4, 31)], ["480p", "720p", "1080p"],
         end=True, name="Seedance 2.5"),
    _vid("seedance-2-0-fast-image-to-video-basic", "2026-03-01", [f"{i}s" for i in range(4, 16)], ["480p", "720p"],
         name="Seedance 2.0 Fast"),
    _vid("minimax-h3-max-image-to-video", "2026-10-25", ["6s", "10s"], ["768p", "1080p"], privacy="private",
         name="MiniMax H3 Max"),
    _vid("grok-imagine-1-5-image-to-video-private", "2026-07-01", ["6s", "10s"], ["480p", "720p"], audio=False,
         privacy="private", name="Grok Imagine 1.5"),
    _vid("kling-o3-pro-reference-to-video", "2026-03-20", ["5s", "10s", "15s"], ["720p", "1080p"], name="Kling O3 Pro R2V"),
    _img("nano-banana-pro-edit", "2025-11-20", {"resolutions": {"1K": {"usd": 0.18}, "2K": {"usd": 0.23}},
                                                "upscale": {"2x": {"usd": 0.02}, "4x": {"usd": 0.08}}}, 3,
         name="Nano Banana Pro"),
    _img("seedream-v5-pro-edit", "2026-05-01", {"generation": {"usd": 0.06}, "upscale": {"2x": {"usd": 0.02}}}, 3,
         name="Seedream V5 Pro"),
    _img("seedream-v5-pro", "2026-05-01", {"resolutions": {"1K": {"usd": 0.06}, "2K": {"usd": 0.11}}}, name="Seedream V5 Pro"),
    _img("krea-2-turbo", "2026-09-01", {"resolutions": {"1K": {"usd": 0.04}, "2K": {"usd": 0.06}}}, privacy="private",
         name="Krea 2 Turbo"),
    {"id": "tts-kokoro", "type": "tts", "created": _ts("2025-03-19"), "tokentide": _tt("private"),
     "model_spec": {"name": "Kokoro Text to Speech", "privacy": "private", "pricing": {"input": {"usd": 3.5}},
                    "voices": ["af_sky", "am_adam", "bf_emma", "ef_dora"]}},
    {"id": "tts-xai-v1-studio", "type": "music", "created": _ts("2026-04-17"), "tokentide": _tt("private"),
     "model_spec": {"name": "xAI TTS v1", "privacy": "private",
                    "pricing": {"per_thousand_characters": {"usd": 0.01875}}, "prompt_character_limit": 5000,
                    "voices": ["eve", "ara", "leo"], "default_voice": "eve",
                    "supports_custom_voice_id": False, "supports_language_code": True, "supports_speed": True}},
    # A voice model on the queued audio route (type music, billed per thousand characters), like ElevenLabs TTS v4.
    {"id": "elevenlabs-tts-v4", "type": "music", "created": _ts("2026-09-29"), "tokentide": _tt("anonymized"),
     "model_spec": {"name": "ElevenLabs TTS v4", "privacy": "anonymized",
                    "pricing": {"per_thousand_characters": {"usd": 0.092}}, "prompt_character_limit": 5000,
                    "voices": ["Aria", "Roger", "Sarah"], "default_voice": "Aria",
                    "supports_custom_voice_id": True, "supports_speed": False}},
    {"id": "elevenlabs-tts-v4-turbo", "type": "music", "created": _ts("2026-09-29"), "tokentide": _tt("anonymized"),
     "model_spec": {"name": "ElevenLabs TTS v4 Turbo", "privacy": "anonymized",
                    "pricing": {"per_thousand_characters": {"usd": 0.046}}, "prompt_character_limit": 5000,
                    "voices": ["Aria", "Roger", "Sarah"], "default_voice": "Aria",
                    "supports_custom_voice_id": True, "supports_speed": False}},
    {"id": "lyria-3-pro", "type": "music", "created": _ts("2026-05-22"), "tokentide": _tt("anonymized"),
     "model_spec": {"name": "Lyria 3 Pro", "privacy": "anonymized", "pricing": {"generation": {"usd": 0.1}},
                    "supports_force_instrumental": False, "supports_lyrics": False, "prompt_character_limit": 5000}},
    {"id": "elevenlabs-music-v2-5", "type": "music", "created": _ts("2026-09-15"), "tokentide": _tt("anonymized"),
     "model_spec": {"name": "ElevenLabs Music v2.5", "privacy": "anonymized",
                    "pricing": {"durations": {"60": {"usd": 0.69, "min_seconds": 3, "max_seconds": 60},
                                              "600": {"usd": 6.9, "min_seconds": 541, "max_seconds": 600}}},
                    "supports_force_instrumental": True, "min_duration": 3, "max_duration": 600, "default_duration": 60}},
    {"id": "elevenlabs-music", "type": "music", "created": _ts("2026-02-22"), "tokentide": _tt("anonymized"),
     "model_spec": {"name": "ElevenLabs Music", "privacy": "anonymized",
                    "pricing": {"durations": {"60": {"usd": 0.69, "min_seconds": 3, "max_seconds": 60}}},
                    "supports_force_instrumental": True, "min_duration": 3, "max_duration": 600, "default_duration": 60}},
    {"id": "sonilo-v1-1-music", "type": "music", "created": _ts("2026-07-21"), "tokentide": _tt("anonymized"),
     "model_spec": {"name": "Sonilo V1.1 Music", "privacy": "anonymized",
                    "pricing": {"per_second": {"usd": 0.002875}},
                    "supports_force_instrumental": False, "min_duration": 1, "max_duration": 600, "default_duration": 90}},
    {"id": "ace-step-15", "type": "music", "created": _ts("2026-02-23"), "tokentide": _tt("anonymized"),
     "model_spec": {"name": "ACE-Step 1.5", "privacy": "anonymized",
                    "pricing": {"durations": {"60": {"usd": 0.03, "min_seconds": 60, "max_seconds": 60}}},
                    "duration_options": [60, 90, 120], "min_duration": 60, "max_duration": 210, "default_duration": 60,
                    "supports_force_instrumental": False, "supports_lyrics": True}},
    {"id": "minimax-music-v2", "type": "music", "created": _ts("2026-02-22"), "tokentide": _tt("anonymized"),
     "model_spec": {"name": "MiniMax Music 2.0", "privacy": "anonymized", "pricing": {"generation": {"usd": 0.04}},
                    "supports_lyrics": True, "lyrics_required": True, "supports_force_instrumental": False}},
    {"id": "seed-audio-1-0", "type": "music", "created": _ts("2026-06-29"), "tokentide": _tt("anonymized"),
     "model_spec": {"name": "Seed Audio 1.0", "privacy": "anonymized", "pricing": {"per_second": {"usd": 0.002875}},
                    "default_voice": "Describe in prompt", "supports_speed": True}},
    {"id": "elevenlabs-sound-effects-v2", "type": "music", "created": _ts("2026-02-28"), "tokentide": _tt("anonymized"),
     "model_spec": {"name": "ElevenLabs Sound Effects", "privacy": "anonymized",
                    "pricing": {"per_second": {"usd": 0.0023}},
                    "supports_force_instrumental": False, "supports_loop": True,
                    "min_duration": 1, "max_duration": 22, "default_duration": 7, "prompt_character_limit": 450}},
    {"id": "sonilo-v1-1-sound-effects", "type": "music", "created": _ts("2026-07-21"), "tokentide": _tt("anonymized"),
     "model_spec": {"name": "Sonilo V1.1 Sound Effects", "privacy": "anonymized",
                    "pricing": {"per_second": {"usd": 0.00207}},
                    "supports_force_instrumental": False, "supports_loop": False,
                    "min_duration": 1, "max_duration": 180, "default_duration": 8, "prompt_character_limit": 4096}},
    {"id": "mmaudio-v2-text-to-audio", "type": "music", "created": _ts("2026-02-28"), "tokentide": _tt("anonymized"),
     "model_spec": {"name": "MMAudio V2", "privacy": "anonymized",
                    "pricing": {"per_second": {"usd": 0.00092}},
                    "supports_force_instrumental": False, "supports_loop": False,
                    "min_duration": 1, "max_duration": 30, "default_duration": 5, "prompt_character_limit": 500}},
    {"id": "elevenlabs/scribe-v2", "type": "asr", "created": _ts("2026-05-01"), "tokentide": _tt("anonymized"),
     "model_spec": {"name": "ElevenLabs Scribe V2", "privacy": "anonymized"}},
    {"id": "nvidia/parakeet-tdt-0.6b-v3", "type": "asr", "created": _ts("2025-11-01"), "tokentide": _tt("private"),
     "model_spec": {"name": "Parakeet ASR", "privacy": "private"}},
    {"id": "mock-vision", "type": "text", "tokentide": _tt("private"),
     "model_spec": {"privacy": "private", "capabilities": {"supportsVision": True}}},
]


# Arena's leaderboard dataset as Hugging Face's dataset viewer serves it (lmarena-ai/leaderboard-dataset, CC BY 4.0):
# rows grouped by category, the first ones cached (/first-rows), the rest paged (/rows). Names as Arena writes them.
def _arena(category, items, date="2026-11-17"):
    return [{"model_name": n, "organization": "", "license": "Proprietary", "rating": r, "rating_lower": r - 9,
             "rating_upper": r + 9, "variance": 20.0, "vote_count": 5000, "rank": i + 1, "category": category,
             "leaderboard_publish_date": date} for i, (n, r) in enumerate(items)]


ARENA = {
    "image_to_video": _arena("overall", [("Veo 3.1 (Audio)", 1400), ("Veo 3.1 Fast (Audio)", 1390),
                                         ("Kling 3.0 Pro", 1350), ("Dreamina Seedance 2.5 (720p)", 1300),
                                         ("Dreamina Seedance 2.5 Flash (720p)", 1280),
                                         ("Seedance 2.0 Fast (720p)", 1250), ("Utopai X", 1450)], "2026-11-09"),
    "text_to_video": _arena("overall", [("Veo 3.1 (Audio)", 1360)], "2026-11-09"),
    # Product images rank on multi-image editing, which comes after two other categories and past the cached rows.
    "image_edit": _arena("overall", [("Seedream 5.0 Pro", 1392), ("Gemini 3 Pro Image (nano-banana-pro, 2K)", 1391)])
    + _arena("agentic", [("Seedream 5.0 Pro", 1300)])
    + _arena("multi_image_edit", [("Gemini 3 Pro Image (nano-banana-pro, 2K)", 1364), ("Seedream 5.0 Pro", 1412)]),
    "text_to_image": _arena("overall", [("Seedream 5.0 Pro", 1249), ("Krea 2 Turbo", 1115)]),
}
ARENA_FIRST_ROWS = 4  # the viewer caches the first 100 rows; 4 here, so the multi-image category needs paging


def list_price(b, kind):
    m = b.get("model", "")
    if kind == "audio":
        chars = b.get("character_count") or (len(b.get("prompt") or "") if "tts" in m else 0)
        if chars:
            rate_1k = 0.046 if "turbo" in m else (0.01875 if "xai" in m else 0.092)
            return round(rate_1k * chars / 1000, 6)
        if "lyria" in m:
            return 0.10
        if "ace-step" in m:
            return 0.03
        if "elevenlabs-music" in m:
            return round(0.69 * max(1, int((float(b.get("duration_seconds") or 30) + 59) // 60)), 4)
        if "sonilo-v1-1-music" in m:
            return round(0.002875 * float(b.get("duration_seconds") or 30), 4)
        if "elevenlabs-sound-effects" in m:
            return round(0.0023 * float(b.get("duration_seconds") or 2), 4)
        if "sonilo-v1-1-sound-effects" in m:
            return round(0.00207 * float(b.get("duration_seconds") or 2), 4)
        if "mmaudio" in m:
            return round(0.00092 * float(b.get("duration_seconds") or 2), 4)
        return round(0.004 * float(b.get("duration_seconds") or 30), 4)
    secs = float(str(b.get("duration", "5s")).rstrip("s") or 5)
    if "kling-v4-5" in m:
        rate = 0.246 if b.get("resolution") == "1080p" else 0.062
    elif "muse-video-2" in m:
        rate = 0.05
    elif "veo" in m:
        rate = 0.62
    elif "pro" in m or "max" in m:
        rate = 0.2
    elif "fast" in m or "flash" in m:
        rate = 0.06
    else:
        rate = 0.11
    rate *= 1.25 if b.get("audio") else 1.0
    return round(rate * secs, 4)


def ff(args):
    common.ffmpeg(["-y", *args])


def make_media(d: Path):
    ff(["-f", "lavfi", "-i", "testsrc2=size=768x1344:rate=1", "-frames:v", "1", d / "img.png"])
    ff(["-f", "lavfi", "-i", "testsrc2=size=720x1280:rate=24", "-f", "lavfi", "-i", "sine=frequency=330:sample_rate=48000",
        "-t", "5", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", d / "video.mp4"])
    ff(["-f", "lavfi", "-i", "aevalsrc=0.35*sin(2*PI*210*t)*lt(mod(t\\,1.5)\\,1.1):s=24000:d=4.4", "-c:a", "libmp3lame",
        "-b:a", "96k", d / "speech.mp3"])
    ff(["-f", "lavfi", "-i", "sine=frequency=262:duration=12", "-f", "lavfi", "-i", "sine=frequency=330:duration=12",
        "-filter_complex", "amix=inputs=2", "-c:a", "libmp3lame", d / "music.mp3"])
    for k in ("img.png", "video.mp4", "speech.mp3", "music.mp3"):
        MEDIA[k] = (d / k).read_bytes()


class Mock(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json", headers=None, charge=None):
        data = json.dumps(body).encode() if ctype == "application/json" else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Request-Id", "req_" + uuid.uuid4().hex[:10])
        self.send_header("X-RateLimit-Limit-Requests", "60")
        self.send_header("X-RateLimit-Reset-Requests", "12s")
        if charge is not None:
            STATE["spent"] += charge[0]
            self.send_header("X-Tokentide-Charge-USD", f"{charge[0]:.6f}")
            self.send_header("X-Tokentide-List-Cost-USD", f"{charge[1]:.6f}")
            self.send_header("X-Tokentide-Multiplier", MULT["standard"])
            self.send_header("X-Tokentide-Lane", self.headers.get("X-Tokentide-Lane") or "standard")
            self.send_header("X-Tokentide-Epoch", _dt.date.today().isoformat())
            self.send_header("X-Tokentide-Model-Privacy", "anonymized")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _err(self, http, code, msg, param=None, headers=None):
        self._send(http, {"error": {"message": msg, "type": "tokentide_error", "code": code, "param": param,
                                    "request_id": "req_x"}}, headers=headers)

    def _hang_up(self):
        """The connection ends without an answer."""
        self.close_connection = True
        with contextlib.suppress(OSError):
            self.connection.shutdown(socket.SHUT_RDWR)

    def _path(self):
        p = self.path
        for pre in ("/api/v1", "/v1"):
            if p.startswith(pre):
                return p[len(pre):]
        return p

    def _auth(self):
        a = self.headers.get("Authorization") or ""
        if not a.startswith("Bearer tt_") or a[len("Bearer "):] not in STATE["keys"]:
            self._err(401, "invalid_api_key", "Missing, invalid or revoked API key")
            return False
        return True

    def _plugin(self, p, raw):
        """/api/plugin/* like the web app: JSON only, no-store, keys returned once."""
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self._send(415, {"error": "invalid_request", "message": "Send a JSON body (application/json)."})
        b = json.loads(raw or b"{}")
        bearer = (self.headers.get("Authorization") or "")[len("Bearer "):]
        if p == "/api/plugin/exchange":
            c = STATE["codes"].pop(b.get("code"), None)
            if not c or c["exp"] < time.time():
                return self._send(400, {"error": "invalid_code", "message": "This link code was already used or has expired."})
            if c["connection"] in STATE["revoked_connections"]:
                return self._send(403, {"error": "connection_revoked", "message": "The connection was revoked."})
            return self._send(200, issue_key(c["connection"], "plugin_scripts", b.get("install_id") or b["hostname"]), headers={"Cache-Control": "no-store"})
        if p == "/api/plugin/device":
            dc, uc = "ttdev_" + uuid.uuid4().hex + uuid.uuid4().hex[:11], "BCDF-GHJK"
            STATE["devices"][dc] = {"polls": 0, "hostname": b["hostname"]}
            return self._send(200, {"device_code": dc, "user_code": uc, "verification_uri": f"http://127.0.0.1/link",
                                    "verification_uri_complete": f"http://127.0.0.1/link?code={uc}",
                                    "expires_in": 600, "interval": 1})
        if p == "/api/plugin/device/token":
            d = STATE["devices"].get(b.get("device_code"))
            if not d:
                return self._send(400, {"error": "expired_token", "message": "The sign-in request expired."})
            d["polls"] += 1
            if d["polls"] < 2:  # the user approves on the website between the first and second poll
                return self._send(400, {"error": "authorization_pending", "message": "Waiting for the approval."})
            del STATE["devices"][b["device_code"]]
            return self._send(200, issue_key("device_1", "plugin_device", b.get("install_id") or d["hostname"]))
        if p in ("/api/plugin/keys/rotate", "/api/plugin/keys/revoke"):
            k = STATE["keys"].get(bearer)
            if not k:
                return self._send(401, {"error": "invalid_api_key", "message": "Send a live plugin key."})
            del STATE["keys"][bearer]
            if p.endswith("/revoke"):
                return self._send(200, {"object": "plugin_key", "revoked": True})
            return self._send(200, issue_key(k["connection"], k["origin"], k["machine"]))
        return self._send(404, {"error": "not_found", "message": p})

    def _charge(self, list_usd):
        m = float(MULT["lowtide"] if self.headers.get("X-Tokentide-Lane") == "lowtide" else MULT["standard"])
        return (round(list_usd * m, 6), list_usd)

    def _arena(self):
        """Hugging Face's dataset viewer for Arena's dataset (no key; it answers 503 now and then)."""
        from urllib.parse import parse_qs, urlparse
        q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
        rows = ARENA.get(q.get("config"))
        if q.get("dataset") != "lmarena-ai/leaderboard-dataset" or rows is None or q.get("split") != "latest":
            return self._send(404, {"error": "Not found"})
        wrap = lambda rs, start: [{"row_idx": start + i, "row": r, "truncated_cells": []} for i, r in enumerate(rs)]
        if self.path.startswith("/first-rows"):
            return self._send(200, {"dataset": q["dataset"], "config": q["config"], "split": "latest", "features": [],
                                    "rows": wrap(rows[:ARENA_FIRST_ROWS], 0), "truncated": len(rows) > ARENA_FIRST_ROWS})
        STATE["arena_pages"] = STATE.get("arena_pages", 0) + 1
        if STATE["arena_pages"] == 1:
            return self._send(503, {"error": "Service Temporarily Unavailable"})
        off, n = int(q.get("offset", 0)), min(100, int(q.get("length", 100)))
        return self._send(200, {"features": [], "rows": wrap(rows[off:off + n], off), "num_rows_total": len(rows),
                                "num_rows_per_page": 100, "partial": False})

    def do_GET(self):
        if self.path.startswith(("/first-rows", "/rows")):
            return self._arena()
        if self.path.startswith("/plugin-manifest"):  # the public marketplace's plugin.json (doctor's update check)
            return self._send(200, {"name": "tokentide", "version": STATE.get("published_version", "99.0.0")})
        p = self._path()
        if p.startswith("/status"):
            return self._send(200, {"object": "status", "status": "operational",
                                    "components": {"tokentide_api": "operational", "market": "operational",
                                                   "upstream_venice": "operational"}})
        if p.startswith("/market"):
            # GET /v1/market's shape: `standard` and `lowtide` at the top level.
            return self._send(200, {"object": "market", "epoch": {"id": "2026-11-02", "state": "open", "seconds_to_reset": 54903},
                                    "standard": {"multiplier": MULT["standard"], "savings_pct": 29},
                                    "lowtide": {"open": True, "multiplier": MULT["lowtide"], "savings_pct": 50.3}})
        if not self._auth():
            return
        if p.startswith("/models/pareto"):
            if not STATE.get("serve_pareto"):
                return self._err(404, "not_found", "pareto disabled for fallback test")
            from urllib.parse import parse_qs, urlparse
            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            cat = q.get("category", "text")
            pareto_payloads = {
                "video_i2v": {
                    "cost_unit": "usd_per_5s_video",
                    "data": [
                        {"id": "seedance-2-5-flash-image-to-video-basic", "name": "Seedance 2.5 Flash", "creator": "ByteDance",
                         "quality_score": 1105.0, "is_pareto": True, "frontier_rank": 1, "sources": ["artificial_analysis", "arena_hf"],
                         "pricing": {"standard_unit_usd": "0.213000", "list_unit_usd": "0.300000"}},
                        {"id": "muse-video-2-image-to-video", "name": "Muse Video 2", "creator": "Meta",
                         "quality_score": 1183.0, "is_pareto": True, "frontier_rank": 2, "sources": ["artificial_analysis", "arena_hf"],
                         "pricing": {"standard_unit_usd": "0.177500", "list_unit_usd": "0.250000"}},
                        {"id": "kling-v4-5-preview-image-to-video", "name": "Kling 4.5 Preview", "creator": "Kling AI",
                         "quality_score": 1194.0, "is_pareto": True, "frontier_rank": 3, "sources": ["artificial_analysis"],
                         "pricing": {"standard_unit_usd": "0.873300", "list_unit_usd": "1.230000"}},
                        {"id": "seedance-2-5-image-to-video-basic", "name": "Seedance 2.5", "creator": "ByteDance",
                         "quality_score": 1108.0, "is_pareto": False, "frontier_rank": None, "sources": ["artificial_analysis", "arena_hf"],
                         "pricing": {"standard_unit_usd": "0.390500", "list_unit_usd": "0.550000"}},
                        {"id": "kling-v3-pro-image-to-video", "name": "Kling V3 Pro", "creator": "Kuaishou",
                         "quality_score": 1060.0, "is_pareto": False, "frontier_rank": None, "sources": ["artificial_analysis", "arena_hf"],
                         "pricing": {"standard_unit_usd": "0.710000", "list_unit_usd": "1.000000"}},
                    ],
                },
                "image": {
                    "cost_unit": "usd_per_image",
                    "data": [
                        {"id": "krea-2-turbo", "name": "Krea 2 Turbo", "creator": "Krea",
                         "quality_score": 1115.0, "is_pareto": True, "frontier_rank": 1, "sources": ["artificial_analysis", "arena_hf"],
                         "pricing": {"standard_unit_usd": "0.042600", "list_unit_usd": "0.060000"}},
                        {"id": "seedream-v5-pro", "name": "Seedream V5 Pro", "creator": "ByteDance",
                         "quality_score": 1249.0, "is_pareto": True, "frontier_rank": 2, "sources": ["artificial_analysis", "arena_hf"],
                         "pricing": {"standard_unit_usd": "0.078100", "list_unit_usd": "0.110000"}},
                    ],
                },
                "image_edit": {
                    "cost_unit": "usd_per_image",
                    "data": [
                        {"id": "nano-banana-pro-edit", "name": "Nano Banana Pro", "creator": "Google",
                         "quality_score": 1364.0, "is_pareto": True, "frontier_rank": 1, "sources": ["artificial_analysis", "arena_hf"],
                         "pricing": {"standard_unit_usd": "0.042600", "list_unit_usd": "0.060000"}},
                        {"id": "seedream-v5-pro-edit", "name": "Seedream V5 Pro", "creator": "ByteDance",
                         "quality_score": 1412.0, "is_pareto": True, "frontier_rank": 2, "sources": ["artificial_analysis", "arena_hf"],
                         "pricing": {"standard_unit_usd": "0.042600", "list_unit_usd": "0.060000"}},
                    ],
                },
                "tts": {
                    "cost_unit": "usd_per_1m_chars",
                    "data": [
                        {"id": "tts-kokoro", "name": "Kokoro Text to Speech", "creator": "Kokoro",
                         "quality_score": 1030.0, "is_pareto": True, "frontier_rank": 1, "sources": ["artificial_analysis"],
                         "pricing": {"standard_unit_usd": "2.485000", "list_unit_usd": "3.500000"}},
                        {"id": "elevenlabs-tts-v4-turbo", "name": "ElevenLabs TTS v4 Turbo", "creator": "ElevenLabs",
                         "quality_score": 1225.0, "is_pareto": True, "frontier_rank": 2, "sources": ["artificial_analysis"],
                         "pricing": {"standard_unit_usd": "32.660000", "list_unit_usd": "46.000000"}},
                    ],
                },
                "music": {
                    "cost_unit": "usd_per_60s_track",
                    "data": [
                        {"id": "ace-step-15", "name": "ACE-Step 1.5", "creator": "ACE",
                         "quality_score": 1020.0, "is_pareto": True, "frontier_rank": 1, "sources": ["artificial_analysis"],
                         "pricing": {"standard_unit_usd": "0.021300", "list_unit_usd": "0.030000"}},
                        {"id": "lyria-3-pro", "name": "Lyria 3 Pro", "creator": "Google",
                         "quality_score": 1195.0, "is_pareto": True, "frontier_rank": 2, "sources": ["artificial_analysis"],
                         "pricing": {"standard_unit_usd": "0.071000", "list_unit_usd": "0.100000"}},
                        {"id": "elevenlabs-music-v2-5", "name": "ElevenLabs Music v2.5", "creator": "ElevenLabs",
                         "quality_score": 1230.0, "is_pareto": True, "frontier_rank": 3, "sources": ["artificial_analysis"],
                         "pricing": {"standard_unit_usd": "0.489900", "list_unit_usd": "0.690000"}},
                    ],
                },
            }
            if cat not in pareto_payloads:
                return self._err(404, "not_found", f"No pareto for {cat}")
            entry = pareto_payloads[cat]
            return self._send(200, {
                "object": "pareto_frontier",
                "category": cat,
                "available_categories": ["text", *pareto_payloads.keys()],
                "score_metric": "elo",
                "cost_unit": entry["cost_unit"],
                "snapshot_date": "2026-12-06",
                "data": entry["data"],
            })
        if p.startswith("/models"):
            t = p.split("type=")[-1] if "type=" in p else "all"
            return self._send(200, {"object": "list", "data": [m for m in MODELS if t == "all" or m["type"] == t]})
        if p.startswith("/account"):
            return self._send(200, {"object": "account", "id": "acct_mock", "principal": "key", "tier": "new", "free_use": False,
                                    "balance": {"available_usd": "20.00", "promo_usd": "0.00", "leased_usd": "0.00",
                                                "spendable_usd": f"{20 - STATE['spent']:.2f}"},
                                    "spend_today": {"charged_usd": f"{STATE['spent']:.4f}", "list_usd": "0", "savings_usd": "0"},
                                    "limits": {"requests_per_minute_per_key": 60, "concurrency": 4,
                                               "image_requests_per_minute": 30,
                                               "spend_velocity_usd_per_minute": "0.69",
                                               "running_requests_usd": "4.32"}})
        if p.startswith("/image/styles"):
            return self._send(200, {"data": ["Cinematic"]})
        self._err(404, "not_found", f"Unknown route {p}")

    def do_PUT(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b""
        if not self.path.startswith("/_mock_blob/"):
            return self._err(404, "not_found", f"Unknown PUT {self.path}")
        uid = self.path[len("/_mock_blob/"):]
        slot = STATE["uploads"].get(uid)
        if not slot or len(raw) > slot["bytes"]:
            return self._err(400, "invalid_request", "Bad blob upload")
        STATE["blobs"][uid] = raw
        return self._send(200, {"ok": True})

    def _open_lpl(self, purpose, multi=False):
        hdr = self.headers.get("X-Tokentide-Upload")
        if not hdr:
            return []
        entries = [e.strip() for e in hdr.split(",")] if multi else [hdr.strip()]
        opened = []
        for e in entries:
            m = re.fullmatch(r"(upl_[0-9A-HJKMNP-TV-Z]{26})\s*;\s*key=([A-Za-z0-9+/=_-]+)", e)
            if not m:
                self._err(400, "invalid_request", "Malformed X-Tokentide-Upload", param="x-tokentide-upload")
                return None
            uid, k = m.group(1), base64.b64decode(m.group(2))
            slot = STATE["uploads"].pop(uid, None)
            blob = STATE["blobs"].pop(uid, None)
            if not slot or blob is None or len(k) != 32 or slot["purpose"] != purpose:
                self._err(400, "invalid_request", "Invalid or unknown upload slot", param="x-tokentide-upload")
                return None
            if hashlib.sha256(blob).hexdigest() != slot["sha256"]:
                self._err(400, "invalid_request", "Checksum mismatch", param="x-tokentide-upload")
                return None
            opened.append({"uid": uid, "bytes": len(blob) - 28, "filename": slot["filename"]})
        STATE["lpl_used"].append({"purpose": purpose, "count": len(opened), "files": opened})
        return opened

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b""
        if self.path.startswith("/api/plugin/"):
            return self._plugin(self.path, raw)
        if not self._auth():
            return
        if len(raw) > 4_500_000:
            return self._err(413, "payload_too_large", "Request body exceeds 4.5 MB")
        p = self._path()
        ctype = self.headers.get("Content-Type") or ""
        b = json.loads(raw or b"{}") if "json" in ctype else {}
        if p == "/uploads":
            if STATE["lpl_disabled"]:
                return self._err(503, "service_unavailable", "Large Payload Lane not enabled")
            uid = "upl_" + ("0123456789ABCDEFGHJKMNPQRS"[:20] + uuid.uuid4().hex[:6].upper().replace("I", "1").replace("L", "1").replace("O", "0").replace("U", "V"))[:26]
            STATE["uploads"][uid] = {"purpose": b["purpose"], "bytes": b["bytes"], "sha256": b["sha256"],
                                     "filename": b.get("filename") or "image.bin"}
            host_hdr = self.headers.get("Host") or "127.0.0.1"
            return self._send(200, {"object": "upload", "upload_id": uid,
                                    "upload_url": f"http://{host_hdr}/_mock_blob/{uid}",
                                    "method": "PUT", "headers": {"content-type": "application/octet-stream"},
                                    "max_bytes": b["bytes"]})
        if p.startswith("/image/"):
            STATE["image_calls"] += 1
            if STATE["image_calls"] == 3:
                return self._err(429, "rate_limited", "Image requests per minute exceeded", headers={"Retry-After": "1"})
            STATE["image_bodies"].append((p, {k: v for k, v in b.items() if k not in ("image", "images")}))
        if p == "/image/generate":
            n_img = int(b.get("variants", 1))
            return self._send(200, {"id": "gen", "images": [base64.b64encode(MEDIA["img.png"]).decode()] * n_img},
                              charge=self._charge(0.06 * n_img))
        if p == "/image/multi-edit":
            lpl = self._open_lpl("image_multi_edit", multi=True)
            if lpl is None:
                return
            img_count = len(lpl) if lpl else len(b.get("images", []))
            if "modelId" not in b or not 2 <= img_count <= 8:
                return self._send(400, {"error": "modelId and 2-8 images required"})
            return self._send(200, MEDIA["img.png"], "image/png", charge=self._charge(0.23))
        if p in ("/image/edit", "/image/background-remove", "/image/upscale"):
            purpose = {"/image/edit": "image_edit", "/image/background-remove": "image_background_remove",
                       "/image/upscale": "image_upscale"}[p]
            lpl = self._open_lpl(purpose, multi=False)
            if lpl is None:
                return
            if not lpl and not b.get("image"):
                return self._err(400, "invalid_request", "image is required", param="image")
            return self._send(200, MEDIA["img.png"], "image/png", charge=self._charge(0.04))
        if p in ("/video/quote", "/audio/quote") and b.get("model"):
            # Like Tokentide: a value the model doesn't list is refused before Venice, naming the parameter.
            m = next((x for x in MODELS if x["id"] == b["model"]), None)
            cons = ((m or {}).get("model_spec") or {}).get("constraints") or {}
            ress = cons.get("resolutions")
            if b.get("resolution") and ress and b["resolution"] not in ress:
                return self._err(400, "invalid_request", f"resolution must be one of {', '.join(ress)} for "
                                 f"`{b['model']}` (values are case-sensitive).", param="resolution")
            if p.startswith("/video/") and b.get("audio") is False and cons.get("audio_configurable") is False:
                return self._err(400, "invalid_request", f"audio cannot be disabled for `{b['model']}`.", param="audio")
        if p in ("/video/quote", "/audio/quote"):
            kind = p.split("/")[1]
            # Venice's quote schemas reject unknown fields, and Tokentide forwards free quotes as sent.
            allowed = QUOTE_FIELDS[kind]
            extra = sorted(k for k in b if k not in allowed)
            if extra:
                return self._send(400, {"error": "Invalid request parameters",
                                        "details": {"_errors": [f"Unrecognized key(s) in object: {extra}"]},
                                        "issues": [{"code": "unrecognized_keys", "keys": extra, "path": [],
                                                    "message": "Unrecognized key(s) in object"}]})
            if STATE["quote"] is not None:
                return self._send(*STATE["quote"])
            lp = list_price(b, kind)
            ch = self._charge(lp)[0]
            return self._send(200, {"quote": ch, "tokentide": {"list_cost_usd": lp, "charge_usd": ch,
                                                               "multiplier": MULT["standard"], "lane": "standard",
                                                               "queue_open": True,
                                                               "queue_closes_at": f"{_dt.date.today()}T23:14:00Z"}})
        if p in ("/video/queue", "/audio/queue"):
            kind = p.split("/")[1]
            key = self.headers.get("Idempotency-Key")
            STATE["keys_sent"].append(key)
            fault = STATE["queue_faults"].pop(0) if STATE["queue_faults"] else None
            if fault == "drop":
                return self._hang_up()
            allowed = {"model", "prompt", "negative_prompt", "duration", "resolution", "aspect_ratio", "audio",
                       "image_url", "end_image_url", "reference_image_urls", "elements", "seed", "duration_seconds",
                       "force_instrumental", "loop", "lyrics_prompt", "lyrics_optimizer", "voice",
                       "language_code", "speed"} - {STATE["refused_field"]}
            bad = sorted(set(b) - allowed)
            if bad:
                return self._err(400, "invalid_request", f"Unknown field {bad[0]}", param=bad[0])
            if key in STATE["idem"]:
                return self._err(409, "duplicate_request", "A request with this Idempotency-Key was already accepted in "
                                 "the last 24 hours. Results are never replayed.")
            STATE["queue_calls"] += 1
            if STATE["queue_calls"] == 1:  # like Tokentide's spend velocity: the minute is full, the next one admits it
                return self._err(429, "rate_limited", "Spend velocity limit reached: this account's requests that finished "
                                 "this minute cost $0.72 at the Venice list price, whatever they were charged, and the limit "
                                 "is $0.69 per minute. Retry in 1 s, when the next minute starts.", headers={"Retry-After": "1"})
            unfinished = [j for j in STATE["jobs"].values() if not j["gone"]]
            if len(unfinished) >= 8:
                return self._err(429, "rate_limited", "Too many unfinished jobs", headers={"Retry-After": "2"})
            if key:
                STATE["idem"].add(key)  # only now: a request refused above leaves its key free
            if kind == "audio":
                STATE["audio_bodies"].append(dict(b))
            qid = uuid.uuid4().hex[:10]
            STATE["jobs"][qid] = {"n": 0, "kind": kind, "gone": False, "model": b["model"]}
            if fault:  # accepted, so it runs and is charged, but this client never learns its id
                STATE["jobs"][qid]["gone"] = True
                STATE["spent"] += self._charge(list_price(b, kind))[0]
                if fault == "hold":
                    STATE["release"].wait(60)
                return self._hang_up()
            return self._send(200, {"model": b["model"], "queue_id": qid} if kind == "video" else
                              {"model": b["model"], "queue_id": qid, "status": "QUEUED"},
                              charge=self._charge(list_price(b, kind)))
        if p in ("/video/retrieve", "/audio/retrieve"):
            if STATE["retrieve_down"]:
                return self._hang_up()
            job = STATE["jobs"].get(b.get("queue_id"))
            if not job or job["gone"]:
                return self._err(404, "not_found", "Unknown queue_id")
            job["n"] += 1
            if job["n"] < 2:
                return self._send(200, {"status": "PROCESSING", "average_execution_time": 3000, "execution_duration": 900})
            if b.get("delete_media_on_completion", True) is not False:
                job["gone"] = True  # Tokentide deletes after delivery by default
            if job["kind"] == "audio":
                return self._send(200, MEDIA["speech.mp3" if "tts" in job.get("model", "") else "music.mp3"], "audio/mpeg")
            return self._send(200, MEDIA["video.mp4"], "video/mp4")
        if p in ("/video/complete", "/audio/complete"):
            if set(b) - {"queue_id"}:
                bad = sorted(set(b) - {"queue_id"})[0]
                return self._err(400, "invalid_request", f"Unknown field {bad}", param=bad)
            job = STATE["jobs"].get(b.get("queue_id"))
            if job:
                job["gone"] = True
            return self._send(200, {"success": True})
        if p == "/audio/speech":
            if len(b.get("input", "")) > 4096:
                return self._err(400, "invalid_request", "input over 4096 characters", param="input")
            return self._send(200, MEDIA["speech.mp3"], "audio/mpeg", charge=self._charge(0.002))
        if p == "/audio/transcriptions":
            fmt = re.search(rb'name="response_format"\r\n\r\n([^\r]*)\r\n', raw)
            if fmt and fmt.group(1) not in (b"json", b"text"):
                return self._err(400, "invalid_request", 'response_format must be "json" or "text"',
                                 param="response_format")
            mod = re.search(rb'name="model"\r\n\r\n([^\r]*)\r\n', raw)
            mod_s = mod.group(1).decode("utf-8", "replace") if mod else ""
            if mod_s == "elevenlabs/scribe-v2" and STATE.get("block_scribe"):
                return self._err(403, "model_not_allowed", "Key privacy mode 'private' hides elevenlabs/scribe-v2")
            fname_m = re.search(rb'filename="([^"]+)"', raw)
            fname_s = fname_m.group(1).decode("utf-8", "replace").lower() if fname_m else ""
            if ("music" in fname_s or "score" in fname_s) and not STATE.get("music_has_vocals"):
                return self._send(200, {"text": "", "words": []}, charge=self._charge(0.001))
            words = "Stop scrolling this bottle keeps water ice cold for a full day".split()
            if mod_s == "elevenlabs/scribe-v2":
                # Accurate word timings matching speech.mp3's three voiced bursts (0-1.10, 1.50-2.60, 3.00-4.10),
                # leaving silences 1.10-1.50s and 2.60-3.00s cleanly between words.
                groups = [(words[:2], 0.05, 1.05), (words[2:8], 1.55, 2.55), (words[8:], 3.05, 4.05)]
                out = []
                for grp, gs, ge in groups:
                    step = (ge - gs) / len(grp)
                    for idx, w in enumerate(grp):
                        out.append({"word": w, "start": round(gs + idx * step, 3),
                                    "end": round(gs + (idx + 0.85) * step, 3)})
            else:
                # Parakeet-like imprecise timings that drift across the real silences.
                out, t = [], 0.2
                for w in words:
                    out.append({"word": w, "start": round(t, 2), "end": round(t + 0.28, 2)})
                    t += 0.33
            return self._send(200, {"text": " ".join(words), "words": out}, charge=self._charge(0.001))
        if p == "/chat/completions":
            content = json.dumps({"results": [{"image": "candidate", "scores": {"product_shape": 5, "label_logo": 4},
                                               "pass": True, "issues": [], "fix": ""}]})
            return self._send(200, {"choices": [{"message": {"role": "assistant", "content": content}}]},
                              charge=self._charge(0.003))
        self._err(404, "not_found", f"Unknown route {p}")


class SiteRedirect(BaseHTTPRequestHandler):
    """A front host that answers like tokentide.app's API host used to: 308 to another origin of the same site."""
    protocol_version = "HTTP/1.1"
    target = ""

    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n:
            self.rfile.read(n)
        self.send_response(308)
        self.send_header("Location", f"{self.target}{self.path}")
        self.send_header("Content-Length", "0")
        self.end_headers()


SPEC = {
    "id": "v01", "title": "Ice test", "status": "draft", "aspect_ratio": "9:16", "target_duration_s": 7,
    "budget_usd": 5, "platforms": ["tiktok", "instagram", "x"],
    "concept": {"objective": "reach", "pillar": "demo", "format": "satisfying-demo", "awareness_level": "problem-aware",
                "hook": {"text": "24 HOURS LATER…", "vo": "Stop scrolling.", "visual": "ice clinks"}, "cta": "send"},
    "product_descriptor": "matte sage-green 750 ml steel bottle with white NOVA wordmark and bamboo cap",
    "shots": [
        {"id": "s1", "purpose": "hook",
         "keyframe": {"mode": "multi-edit", "model": "@keyframe", "inputs": ["assets/scenes/counter_k1.png",
                                                                           "assets/product/front_cutout.png"],
                      "prompt": "Place the bottle from image 2 on the counter in image 1, morning light from the left",
                      "resolution": "2K", "n": 2},
         "video": {"model": "@i2v", "prompt": "slow push-in, ice cubes drop in", "duration": "5s",
                   "resolution": "720p", "audio": False, "takes": 1},
         "edit": {"in": 0.0, "out": 3.0, "zoom": "push"}},
        {"id": "s2", "purpose": "payoff",
         "keyframe": {"mode": "edit", "model": "@keyframe", "inputs": ["assets/product/front.jpg"],
                      "prompt": "Same bottle on a gym bench, condensation droplets", "n": 2},
         "video": {"model": "@i2v_audio", "prompt": "hand twists cap, ice clinks", "duration": 5,
                   "resolution": "720p", "audio": True, "takes": 2},
         "edit": {"in": 0.5, "out": 4.5, "speed": 1.1, "transition": {"type": "slideleft", "duration": 0.2}}},
    ],
    "voiceover": {"enabled": True, "model": "@tts", "voice": "af_sky", "speed": 1.0, "offset": 0.1,
                  "script": "Stop scrolling. This bottle keeps water ice cold for a full day."},
    "music": {"volume": 0.25, "duck": True, "vocal_pocket": True,
              "generate": {"model": "@music", "prompt": "upbeat minimal electronic, bright plucks, 110 bpm",
                           "duration_seconds": 12, "force_instrumental": True}},
    "sfx": [{"name": "sfx_whoosh", "layer": "editorial", "at": "s2", "offset": -0.1, "volume": 0.45,
             "generate": {"model": "@sfx", "prompt": "short airy whoosh transition, dry studio, no music", "duration_seconds": 1}},
            {"name": "sfx_room_ambience", "layer": "ambience", "at": "s1", "until": "s2", "offset": -0.2, "volume": 0.35,
             "generate": {"model": "@sfx", "prompt": "quiet kitchen morning room tone, soft air hum, no music, no speech", "duration_seconds": 4}}],
    "audio_mix": {"keep_clip_audio": True, "clip_audio_volume": 0.2},
    "captions": {"style": "highlight", "font": "Anton", "words_per_chunk": 3},
    "overlays": [{"type": "text", "style": "hook", "text": "24 HOURS LATER…", "start": 0, "end": 2.2},
                 {"type": "text", "style": "label", "text": "AI-generated", "start": 0, "end": 99},
                 {"type": "image", "file": "assets/brand/logo.png", "position": "top-right", "width": 160, "start": 4}],
    "cover": {"time": 0.6, "text": "ICE AFTER\\N24 HOURS?"},
    "packaging": {"keywords": ["insulated bottle"],
                  "tiktok": {"caption": "insulated bottle test: 24 hours later", "hashtags": ["#insulatedbottle", "#gymtok", "#hydration"]},
                  "instagram": {"caption": "Insulated bottle vs. a full day in a hot car", "hashtags": ["#insulatedbottle"],
                                "alt_text": "Green steel bottle with ice", "trial_reel": True},
                  "x": {"text": "We left it in a hot car for 24h. Guess what was still inside?", "reply": "Would you trust it?"}},
    "claims": [{"claim": "keeps water cold 24 hours", "evidence": "lab report LR-2026-04", "status": "substantiated"}],
    "disclosure": {"ai_generated": True, "paid_partnership": False, "on_screen_label": "AI-generated"},
}


def check_paid_jobs(run, check, env, work, root):
    """A paid job is never paid twice nor dropped: the command is killed, the network fails, the key is revoked, an
    older version left the jobs file, or the same single job is asked for again."""
    import audio
    import video as V

    proj = work / "projects" / "selftest-jobs"
    shutil.copytree(root, proj, ignore=shutil.ignore_patterns("logs", "clips", "renders", "remotion", "studio"))
    spec, jobs = proj / "briefs/v01.json", proj / "logs/v01_video_jobs.json"
    data = common.load_json(spec)
    for shot in data["shots"]:
        shot["video"] = {k: v for k, v in shot["video"].items() if k not in ("selected", "candidates")}
    common.save_json(spec, data)

    def states(path=jobs):
        return [j["status"] for j in common.load_json(path, default={"jobs": []})["jobs"]]

    def last(path=jobs):
        return (common.load_json(path, default={"jobs": []})["jobs"] or [{}])[-1]

    def call(module, *args, waits=(0,)):
        """Run a script in this process, without its waits. Returns (exit code, output, jobs Tokentide accepted)."""
        out, before, sleep = io.StringIO(), len(STATE["jobs"]), time.sleep
        with patch.dict(os.environ, env, clear=True), patch.object(sys, "argv", [module.__file__, *map(str, args)]), \
                patch.object(time, "sleep", lambda s: sleep(min(s, 0.02))), \
                patch.object(V, "DUPLICATE_WAITS", waits, create=True), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                module.main()
                code = 0
            except SystemExit as e:
                code = e.code or 0
            except module.api.APIError as e:
                code = 1
                print(e)
        return code, out.getvalue(), len(STATE["jobs"]) - before

    def new_takes(*extra, n=1):
        """`run --force` with n more takes of s2, whose earlier takes are left alone."""
        return call(V, "run", "--spec", spec, "--shots", "s2", "--takes", n, "--force", "--poll-seconds", "2", *extra)

    # 1. The command is killed while it queues (an agent's command timeout): two takes answered, two on their way.
    before = len(STATE["jobs"])
    STATE["release"].clear()
    STATE["queue_faults"] = [None, None, "hold", "hold"]
    p = subprocess.Popen([sys.executable, str(HERE / "video.py"), "run", "--spec", str(spec), "--shots", "s1", "--takes",
                          "4"], env=env, cwd=work, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.monotonic() + 40
    while time.monotonic() < deadline and (len(STATE["jobs"]) < before + 4 or states().count("queued") < 2):
        if len(STATE["jobs"]) >= before + 4 and not jobs.exists():
            time.sleep(1)
            break
        time.sleep(0.1)
    p.kill()
    p.wait()
    STATE["release"].set()
    check("a killed run leaves every take in the jobs file",
          sorted(states()) == ["queued", "queued", "submitting", "submitting"], str(states()))
    if jobs.exists():
        code, out, new = call(V, "poll", "--jobs", jobs)
        check("poll after a kill collects the answered takes and pays for none again",
              new == 0 and sorted(states()) == ["done", "done", "lost", "lost"] and "can't be collected" in out,
              f"new={new} {states()} {out[-600:]}")
    code, out, new = call(V, "run", "--spec", spec, "--shots", "s1", "--takes", "4", "--poll-seconds", "2")
    check("run after a kill pays for no take again without --force", new == 0 and "2 lost" in out, f"new={new} {out[-400:]}")
    check("a lost take counts in the project's spend",
          sum(bool(e.get("lost")) and e["usd"] > 0 for e in common.ledger_entries(proj)) == 2)

    # 2. The network fails while queueing.
    STATE["queue_faults"] = ["drop"] * 7
    code, out, new = new_takes()
    check("a take whose request never arrived is sent again with its key and paid once",
          code == 0 and new == 1 and last().get("status") == "done" and "not confirmed" in out
          and len(set(STATE["keys_sent"][-8:])) == 1, f"code={code} new={new} {last()} {out[-500:]}")
    STATE["queue_faults"] = ["cut"]
    code, out, new = new_takes()
    check("a take whose answer is lost is kept as lost, not bought again", new == 1 and last().get("status") == "lost",
          f"new={new} {last()}")
    STATE["refused_field"], data["shots"][1]["video"]["negative_prompt"] = "negative_prompt", "blur"
    common.save_json(spec, data)
    code, out, new = new_takes()
    STATE["refused_field"] = None
    check("a take keeps its saved key when a refused optional field is dropped",
          new == 1 and last().get("status") == "done" and STATE["keys_sent"][-2:] == [last().get("idempotency_key")] * 2,
          f"new={new} {STATE['keys_sent'][-2:]} {last()}")

    # 3. An outage or a revoked key while jobs run says nothing about the jobs.
    def running(**fields):
        """A jobs file with one running, paid take."""
        qid = uuid.uuid4().hex[:10]
        STATE["jobs"][qid] = {"n": 0, "kind": "video", "gone": False, "model": "m"}
        rec = {"key": "s1_t1", "kind": "video", "shot": "s1", "take": 1, "model": "m", "spec": "briefs/v01.json",
               "out": "clips/v01_s1_t1.mp4", "quote_usd": 0.2, "queue_id": qid, "charge_usd": 0.2, "status": "queued",
               "idempotency_key": uuid.uuid4().hex, **fields}
        common.save_json(jobs, {"spec": "briefs/v01.json", "root": str(proj),
                                "jobs": [{k: v for k, v in rec.items() if v is not None}]})

    running()
    STATE["retrieve_down"] = True
    code, out, new = call(V, "poll", "--jobs", jobs, "--max-seconds", "2")
    check("an outage while polling keeps a running job", code == 2 and states() == ["queued"] and last()["errors"] > 6
          and "last answer" in out, f"code={code} {last()} {out[-400:]}")
    STATE["retrieve_down"] = False
    code, out, new = call(V, "poll", "--jobs", jobs, "--max-seconds", "5")
    check("the job is collected once the network is back", code == 0 and states() == ["done"] and new == 0, str(last()))
    running()
    keys, STATE["keys"] = STATE["keys"], {}
    code, out, new = call(V, "poll", "--jobs", jobs, "--max-seconds", "5")
    STATE["keys"] = keys
    check("a revoked key stops the poll with how to link again, and keeps the job",
          code == 1 and states() == ["queued"] and "link_local_scripts" in out, f"code={code} {last()} {out[-300:]}")
    code, out, new = call(V, "poll", "--jobs", jobs, "--max-seconds", "5")
    check("after linking again the job is collected", code == 0 and states() == ["done"] and new == 0, str(last()))

    # 4. Jobs files of plugin 1.8.0.
    running(status="failed", errors=6, last_error="HTTP 0 : Network error: timed out. Is … reachable")
    code, out, new = call(V, "run", "--spec", spec, "--shots", "s1", "--takes", "1", "--poll-seconds", "2")
    check("run doesn't pay again for a job an older version gave up on", new == 0 and "poll --jobs" in out, f"new={new} {out}")
    code, out, new = call(V, "poll", "--jobs", jobs, "--max-seconds", "5")
    check("poll collects a job an older version gave up on", code == 0 and states() == ["done"], str(last()))
    running(status="failed", last_error="job not found — Tokentide refunds failed jobs automatically (then 404)")
    call(V, "poll", "--jobs", jobs, "--max-seconds", "5")
    check("a job that really failed stays failed", states() == ["failed"])
    running(status="planned", queue_id=None, charge_usd=None, idempotency_key=None)
    code, out, new = call(V, "poll", "--jobs", jobs, "--max-seconds", "5")
    check("poll queues an older version's planned take", code == 0 and new == 1 and states() == ["done"], f"{last()} {out[-300:]}")
    running(status="submitting", queue_id=None, charge_usd=None, sent_at="2026-01-01T00:00:00+00:00")
    code, out, new = call(V, "poll", "--jobs", jobs, "--max-seconds", "5")
    check("a request older than its key's 24 hours is never sent again", new == 0 and states() == ["lost"], f"{new} {last()}")

    # 5. `poll` asks again for a take that a `run` still going has just queued: it takes the id that run saved.
    running()
    saved = last()
    STATE["idem"].add(saved["idempotency_key"])
    with patch.dict(os.environ, env, clear=True), patch.object(V, "DUPLICATE_WAITS", ()):
        rec = {**saved, "status": "submitting", "queue_id": None, "sent_at": common.now_iso()}
        try:
            V.submit(rec, {"model": "m", "prompt": "x", "duration": "5s"}, V.JobLog(jobs, {"jobs": [saved]}))
        except (AttributeError, TypeError, V.api.APIError) as e:
            rec["error"] = repr(e)
    check("a take another command queued keeps the id it saved", rec["queue_id"] == saved["queue_id"], str(rec))

    # 6. Single jobs (submit, upscale, audio.py).
    clip = proj / "clips/single.mp4"
    adhoc = proj / "logs/adhoc_video_jobs.json"
    single = ("submit", "--model", "seedance-2-5-image-to-video-basic", "--prompt", "rain", "--out", clip, "--poll-seconds", "0")
    STATE["quote"] = (400, {"error": {"code": "invalid_request", "message": "No price for these parameters"}})
    code, out, new = call(V, *single)
    check("a single job isn't queued when its quote fails", code == 1 and new == 0 and not adhoc.exists(), f"{code} {new} {out}")
    STATE["quote"] = (200, {"quote": None})
    code, out, new = call(V, *single)
    STATE["quote"] = None
    check("a single job isn't queued without a price to cap it", code == 1 and new == 0 and "gave no price" in out, out)
    meta = common.load_json(proj / "project.json")
    common.save_json(proj / "project.json", {**meta, "budget_usd": 0.01})
    code, out, new = call(V, *single)
    music = ("music", "--model", "elevenlabs-music-v2-5", "--prompt", "soft piano", "--duration", "10", "--out",
             proj / "assets/music/single.mp3", "--poll-seconds", "0")
    code2, out2, new2 = call(audio, *music)
    common.save_json(proj / "project.json", meta)
    check("single jobs stop at the project's budget", code == code2 == 3 and new == new2 == 0 and "project budget" in out,
          f"{code} {code2} {new} {new2} {out2[-300:]}")
    STATE["queue_faults"] = ["drop"] * 5
    code, out, new = call(V, *single)
    code2, out2, new2 = call(V, *single)
    check("an unanswered single job is sent again with its key by the same command",
          code == 1 and "Run this command again" in out and new == 0 and code2 == 2 and new2 == 1
          and len(set(STATE["keys_sent"][-6:])) == 1, f"{code} {new} {code2} {new2} {out[-300:]} {out2[-300:]}")
    code, out, new = call(V, *single)
    check("asking for a running single job again collects it", new == 0 and "not paying again" in out, f"{new} {out}")
    code, out, new = call(V, *("wind" if a == "rain" else a for a in single))
    check("another request for the same file is a new job", new == 1, f"{new} {out}")
    results = [call(audio, *music) for _ in range(2)]
    check("running audio.py music again while it runs pays once", [n for _, _, n in results] == [1, 0], str(results))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--keep", action="store_true", help="keep the temp project for inspection")
    ap.add_argument("--workdir")
    a = ap.parse_args()
    work = Path(a.workdir or tempfile.mkdtemp(prefix="vpv_tt_selftest_"))
    work.mkdir(parents=True, exist_ok=True)
    media = work / "_mock_media"
    media.mkdir(exist_ok=True)
    make_media(media)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Mock)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    config = work / "_config"  # a throwaway key-file folder: the real ~/.config/tokentide is never touched
    env = {**os.environ, "TOKENTIDE_BASE_URL": f"http://127.0.0.1:{srv.server_port}/v1",
           "TOKENTIDE_ARENA_URL": f"http://127.0.0.1:{srv.server_port}",
           "TOKENTIDE_PLUGIN_MANIFEST_URL": f"http://127.0.0.1:{srv.server_port}/plugin-manifest",
           "TOKENTIDE_CONFIG_DIR": str(config), "TOKENTIDE_IMAGE_RPM": "30"}
    for k in ("TOKENTIDE_API_KEY", "TOKENTIDE_API_KEY_FILE", "TOKENTIDE_SITE_URL", "TOKENTIDE_NO_UPDATE_CHECK"):
        env.pop(k, None)
    root = work / "projects" / "selftest-bottle"
    spec = root / "briefs" / "v01.json"
    results = []

    def run(name, *args, ok=(0,), expect=(), absent=(), extra_env=None):
        """Runs a script; passes when the exit code is in `ok`, every `expect` text is in its output and no
        `absent` text is (e.g. a key that must never be printed)."""
        t0 = time.time()
        r = subprocess.run([sys.executable, str(HERE / args[0]), *map(str, args[1:])], env={**env, **(extra_env or {})},
                           cwd=work, capture_output=True, text=True)
        out = r.stdout + r.stderr
        missing = [e for e in expect if e not in out] + [f"(must not print) {x[:12]}…" for x in absent if x in out]
        good = r.returncode in ok and not missing
        results.append((good, name, time.time() - t0))
        print(f"{'PASS' if good else 'FAIL'}  {name}  ({time.time() - t0:.1f}s)")
        if not good:
            print((f"missing: {missing}\n" if missing else "") + out[-2500:])
        return r

    def check(name, cond, detail=""):
        results.append((bool(cond), name, 0.0))
        print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"  — {detail}" if detail and not cond else ""))

    def file_key():
        lines = [x for x in (config / "api_key").read_text(encoding="utf-8").splitlines() if x and not x.startswith("#")]
        return lines[0] if lines else ""

    # Sign in once: no key at all -> the scripts tell the agent what to run -> one exchange links the scripts.
    run("no key yet: scripts tell the agent how to link", "doctor.py", "--offline", ok=(1,),
        expect=("link_local_scripts", "auth.py exchange --code", "auth.py login", "never ask the user"))
    code = mint_link_code()
    r = run("link: auth.py exchange --code (from link_local_scripts)", "auth.py", "exchange", "--code", code,
            expect=("linked: key …", "privacy mode all", "daily cap $40"))
    linked = file_key()
    check("key file holds a live key, owner-only", linked in STATE["keys"] and
          (os.name == "nt" or (config / "api_key").stat().st_mode & 0o077 == 0), oct((config / "api_key").stat().st_mode))
    check("the key never reaches the output", linked and linked not in r.stdout + r.stderr)
    run("a link code works once", "auth.py", "exchange", "--code", code, ok=(1,),
        expect=("already used or has expired", "link_local_scripts"))
    run("auth status (masked key, accepted)", "auth.py", "status", expect=(f"key …{linked[-4:]}", "accepted"),
        absent=(linked,))
    # Cloud sandboxes share a hostname: linking another one keeps this one's key, linking this one again replaces it.
    run("another machine with the same hostname links", "auth.py", "exchange", "--code", mint_link_code(),
        expect=("linked: key …",), extra_env={"TOKENTIDE_CONFIG_DIR": str(work / "_config2")})
    check("the first machine's key still works", linked in STATE["keys"])
    run("linking the first machine again", "auth.py", "exchange", "--code", mint_link_code(), expect=("linked: key …",))
    check("it replaces that machine's key only", linked not in STATE["keys"] and file_key() in STATE["keys"]
          and len(STATE["keys"]) == 2, str(STATE["keys"]))
    linked = file_key()
    # A host that answers the sign-in routes with a 308 to another origin of the same site (as api.tokentide.app
    # once did): auth.py re-sends the POST there, over TLS or loopback only, and never to another site.
    redir = ThreadingHTTPServer(("127.0.0.1", 0), SiteRedirect)
    SiteRedirect.target = f"http://127.0.0.1:{srv.server_port}"
    threading.Thread(target=redir.serve_forever, daemon=True).start()
    run("exchange follows a same-site 308", "auth.py", "exchange", "--code", mint_link_code(),
        expect=("linked: key …",), extra_env={"TOKENTIDE_SITE_URL": f"http://127.0.0.1:{redir.server_port}"})
    SiteRedirect.target = f"http://localhost:{srv.server_port}"  # another host: not followed
    run("exchange does not follow a 308 to another host", "auth.py", "exchange", "--code", mint_link_code(), ok=(1,),
        expect=("http_308",), extra_env={"TOKENTIDE_SITE_URL": f"http://127.0.0.1:{redir.server_port}"})
    redir.shutdown()
    import auth  # noqa: E402  (the redirect rule, in process)
    check("same-site rule: api.tokentide.app ↔ tokentide.app only",
          auth.same_site("api.tokentide.app", "tokentide.app") and not auth.same_site("tokentide.app.evil.com", "tokentide.app")
          and not auth.same_site("eviltokentide.app", "tokentide.app") and not auth.same_site("api.tokentide.app", "app"))

    # The key and sign-in codes go to Tokentide hosts or this machine only.
    import apiclient as api  # noqa: E402
    check("key hosts: Tokentide, its Vercel URL and loopback only",
          api.secure_url("https://api.tokentide.app/v1") and api.secure_url("https://tokentide.app/api/plugin/x")
          and api.secure_url("https://tokentide-app.vercel.app/v1") and api.secure_url("http://127.0.0.1:9/v1")
          and not api.secure_url("http://api.tokentide.app/v1") and not api.secure_url("https://evil.example/v1")
          and not api.secure_url("https://tokentide.app.evil.com/v1") and not api.secure_url("https://eviltokentide.app/v1")
          and not api.secure_url("https://x.vercel.app/v1", "tt_live_abc")
          and api.secure_url("https://x.vercel.app/v1", "tt_test_abc"))
    run("the key is not sent to another host", "doctor.py", ok=(1,), expect=("Refusing to send the Tokentide key",),
        absent=(linked,), extra_env={"TOKENTIDE_BASE_URL": "https://evil.example/v1"})
    # A key file in the project folder never replaces the linked key.
    (work / ".tokentide_api_key").write_text("tt_live_planted0000000000000000\n", encoding="utf-8")
    current = file_key()  # the 308 exchange above linked a newer key
    run("the linked key wins over ./.tokentide_api_key", "auth.py", "status", expect=(f"key …{current[-4:]}",),
        absent=(current,))
    (work / ".tokentide_api_key").unlink()

    # common.probe without ffprobe (the plugin-managed FFmpeg ships none) reads `ffmpeg -i` correctly.
    for name, want in (("video.mp4", {"vcodec": "h264", "width": 720, "height": 1280, "pix_fmt": "yuv420p",
                                      "has_audio": True, "acodec": "aac", "sample_rate": 48000, "channels": 1}),
                       ("music.mp3", {"has_audio": True, "acodec": "mp3", "vcodec": None})):
        err = subprocess.run([common.require_ffmpeg(), "-hide_banner", "-nostdin", "-i", str(media / name)],
                             capture_output=True, text=True, encoding="utf-8", errors="replace").stderr
        got = common.parse_ffmpeg_info(err, {"vcodec": None, "has_audio": False})
        bad = {k: got.get(k) for k, v in want.items() if got.get(k) != v}
        check(f"probe without ffprobe: {name}", not bad and got.get("duration", 0) > 1, f"wrong: {bad}")

    run("init project", "init_project.py", "Selftest Bottle", "--root", work / "projects", "--budget-usd", "20")
    ff(["-f", "lavfi", "-i", "testsrc2=size=1200x1600:rate=1", "-frames:v", "1", root / "assets/product/front.jpg"])
    ff(["-f", "lavfi", "-i", "color=c=white:s=400x120,format=rgba", "-frames:v", "1", root / "assets/brand/logo.png"])
    run("doctor (status/market/account/catalog)", "doctor.py", "--project", root, expect=("spend velocity $0.69/min", "running requests up to $4.32"))
    # Updates: the skill ships inside the plugin and reports the plugin's version; doctor tells the agent when the
    # public marketplace publishes a newer one, and never fails because of the check.
    mine = common.skill_version()
    check("the skill reports the version of the plugin it ships in",
          mine and mine == json.loads((common.PLUGIN_ROOT / ".claude-plugin" / "plugin.json").read_text("utf-8"))["version"],
          str(mine))
    run("doctor: a newer published plugin prints [UPDATE] with the update steps", "doctor.py",
        expect=("[UPDATE]", "version 99.0.0 is out", "claude plugin update tokentide@tokentide",
                "codex plugin marketplace upgrade tokentide", "never update mid-production"))
    STATE["published_version"] = mine
    run("doctor: up to date when the marketplace publishes this version", "doctor.py",
        expect=(f"plugin tokentide {mine}", "up to date"), absent=("[UPDATE]",))
    run("doctor: an unreachable marketplace never fails the check", "doctor.py",
        expect=("could not check for updates",), absent=("[UPDATE]",),
        extra_env={"TOKENTIDE_PLUGIN_MANIFEST_URL": "http://127.0.0.1:9/plugin.json"})
    run("doctor: the update check fetches over https only", "doctor.py", expect=("https only",),
        extra_env={"TOKENTIDE_PLUGIN_MANIFEST_URL": "http://evil.example/plugin.json"})
    run("models list (cache)", "models.py", "list", "--type", "all", "--out", root / "models.json")
    r = run("models recommend (tide prices + quotes)", "models.py", "recommend", "--project", root)
    print("\n".join(l for l in r.stdout.splitlines() if l.startswith(("| Premium", "| Balanced", "| Budget", "| Newest", "| Private", "## ", "> "))))
    # The first question of every request: the user names the models, or we recommend Essential / Pro / Max.
    import models as M  # noqa: E402  (name matching and level picking, in process)
    pairs_same = [("Dreamina Seedance 2.5 (720p)", "Seedance 2.5"), ("Kling 3.0 Pro", "Kling V3 Pro"),
                  ("Gemini Omni 1.1 Flash", "Gemini Omni Flash 1.1"), ("Veo 3.1 (Audio)", "Veo 3.1 Full Quality"),
                  ("Veo 3.1 Fast (Audio, 1080p)", "Veo 3.1 Fast"), ("FLUX 3 Video (20260811)", "Flux 3"),
                  ("Grok Imagine Video 1.5 (720p)", "Grok Imagine 1.5"), ("Gemini Nano Banana 2.1", "Nano Banana 2.1"),
                  ("Gemini 3 Pro Image (nano-banana-pro, 2K)", "Nano Banana Pro"),
                  ("Gemini 3.1 Flash-Lite Image (nano-banana-2-lite)", "Nano Banana 2 Lite"),
                  ("GPT-Image-2.6 Sunburst (Medium)", "GPT Image 2.6 Sunburst Edit"), ("Seedream 5.0 Pro", "Seedream V5 Pro"),
                  ("MiniMax H3-Image", "MiniMax H3 Image"), ("Wan 2.7 Image Pro", "Wan 2.7 Pro"),
                  ("Kling 3.0 1080p (Pro)", "Kling V3 Pro"), ("Eleven v4", "ElevenLabs TTS v4")]
    pairs_diff = [("Veo 3.1 Fast (Audio)", "Veo 3.1 Full Quality"), ("Gemini Omni 1.2 Flash", "Gemini Omni Flash 1.1"),
                  ("Qwen-Image-2.1", "Qwen Image 2.1 Pro"), ("MiniMax H3", "MiniMax H3 Max"), ("Wan 3.0", "Wan 3.0 Pro"),
                  ("Dreamina Seedance 2.5 (720p)", "Seedance 2.5 Flash"), ("Kling 3.0 Pro", "Kling V3 Standard"),
                  ("Eleven Music v2.5", "MiniMax Music 2.5"), ("TTS-1", "xAI TTS v1"), ("Eleven v4", "ElevenLabs TTS v4 Turbo")]
    bad = [p for p in pairs_same if not M.same_model(M.name_key(p[0]), M.name_key(p[1]))] + \
          [p for p in pairs_diff if M.same_model(M.name_key(p[0]), M.name_key(p[1]))]
    check("leaderboard names match catalog names (and only those)", not bad, f"wrong: {bad}")
    pts = [{"id": i, "q": q, "p": p} for i, q, p in (("a", 1, 0.05), ("b", 2, 0.06), ("x", 1.5, 0.3), ("c", 3, 0.2),
                                                       ("d", 4, 1.0))]
    front = M.frontier(pts, lambda d: d["p"])
    lv = M.pick_levels(front, lambda d: d["p"])
    check("levels sit on the price/quality frontier", [d["id"] for d in front] == ["a", "b", "c", "d"]
          and [lv[k]["id"] for k in M.LEVELS] == ["b", "c", "d"], str([d["id"] for d in front]))
    (root / "arena.json").unlink(missing_ok=True)  # recommend cached it; read the dataset again
    run("models tiers (Arena ratings x Tokentide prices; estimate for voice, music and SFX)", "models.py", "tiers",
        "--project", root, expect=("| Video |", "| Voice |", "| Music |", "| Sound effects |", "(quote)",
                                   "Arena leaderboard (arena.ai)", "CC BY 4.0", "Arena does not endorse",
                                   "· estimate", "Not rated by Arena", "Pro & Max — SOTA music & sound-effects"))
    arena = common.load_json(root / "arena.json")
    check("Arena's dataset is cached with its licence; product images rank on multi-image editing",
          arena.get("license") == "CC BY 4.0" and arena["boards"]["image_edit"]["category"] == "multi_image_edit"
          and arena["boards"]["video"]["published"] == "2026-11-09", json.dumps(arena)[:300])
    tiers = common.load_json(root / "model_tiers.json")
    got = {lv: tiers["tiers"][lv]["models"] for lv in M.LEVELS}
    dflt = tiers["default"]["models"]
    dflt_tts_line = next((r for r in tiers["default"].get("lines") or [] if r.get("job") == "tts"), {})
    check("default stack is an exact alias of live Pareto/Arena Pro (no hardcoded pins; char-count TTS quote)",
          dflt == got["pro"]
          and bool(dflt.get("i2v")) and bool(dflt.get("i2v_audio"))
          and dflt.get("tts") == "tts-xai-v1-studio"
          and dflt_tts_line.get("basis") == "quote"
          and abs(float(dflt_tts_line.get("list_usd") or 0) - 0.004875) < 0.0005
          and bool(dflt.get("music")) and bool(dflt.get("sfx"))
          and tiers["default"]["total_usd"] > 0 and tiers["default"]["label"] == "quote", json.dumps(tiers.get("default")))
    check("Essential / Pro / Max video, music & SFX come dynamically from frontier (Max requires >=1080p)",
          got["essential"].get("i2v") == "seedance-2-5-image-to-video-basic"
          and got["pro"].get("i2v") == "kling-v3-pro-image-to-video"
          and got["max"].get("i2v") == "veo3.1-full-image-to-video"
          and tiers["tiers"]["pro"].get("video_resolution") == "720p"
          and tiers["tiers"]["max"].get("video_resolution") == "1080p"
          and len(tiers.get("max_sota_video") or []) >= 2
          and any(o["id"] == got["max"]["i2v"] and o.get("default") for o in tiers["max_sota_video"])
          and any(nr["id"] == "seedance-2-6-flash-image-to-video-basic" for nr in (tiers.get("new_releases") or []))
          and got["essential"].get("music") == "ace-step-15"
          and got["pro"].get("music") == "sonilo-v1-1-music"
          and got["max"].get("music") == "lyria-3-pro"
          and got["essential"].get("sfx") == "mmaudio-v2-text-to-audio"
          and got["pro"].get("sfx") == "sonilo-v1-1-sound-effects"
          and got["max"].get("sfx") == "elevenlabs-sound-effects-v2"
          and any(o["id"] == "lyria-3-pro" and o.get("default") for o in (tiers.get("max_sota_music") or []))
          and any(o["id"] == "elevenlabs-music-v2-5" and o.get("force_instrumental") for o in (tiers.get("max_sota_music") or []))
          and any(o["id"] == "elevenlabs-sound-effects-v2" and o.get("supports_loop") for o in (tiers.get("max_sota_sfx") or [])),
          json.dumps({"got": got, "new_releases": tiers.get("new_releases"), "sota_max": tiers.get("max_sota_video")}))
    check("voice, music and SFX levels exclude lyrics-required/speech-only models and never default to ElevenLabs v4",
          got["max"].get("tts") == "elevenlabs-tts-v4-turbo" and got["pro"].get("tts") == "tts-xai-v1-studio"
          and got["essential"].get("tts") == "tts-kokoro"
          and "elevenlabs-tts-v4" not in json.dumps({lv: got[lv] for lv in M.LEVELS}).replace("elevenlabs-tts-v4-turbo", "")
          and "seed-audio-1-0" not in tiers["jobs"]["music"]["frontier"]
          and "minimax-music-v2" not in tiers["jobs"]["music"]["frontier"]
          and tiers["jobs"]["tts"]["basis"] == "estimated" and tiers["jobs"]["sfx"]["basis"] == "estimated"
          and tiers["jobs"]["i2v"]["basis"] == "leaderboard"
          and got["max"].get("keyframe") == "seedream-v5-pro-edit", json.dumps(got))
    check("every level has a total", all(tiers["tiers"][lv]["total_usd"] > 0 and tiers["tiers"][lv]["label"] == "quote"
                                         for lv in M.LEVELS))
    run("models choose --tier default", "models.py", "choose", "--project", root, "--tier", "default",
        expect=(f"@i2v        -> {got['pro']['i2v']}", f"@tts        -> {got['pro']['tts']}",
                f"@music      -> {got['pro']['music']}"))
    run("models cost --tier max (incl. multi-cue auto-scaling for long Lyria video)", "models.py", "cost",
        "--project", root, "--tier", "max", "--videos", "1", "--music-seconds", "330",
        expect=("QUOTE:", "ElevenLabs TTS v4 Turbo", "Lyria 3 Pro", "×2/video", "| **Total** |"))
    run("models choose --tier pro", "models.py", "choose", "--project", root, "--tier", "pro",
        expect=(f"@i2v        -> {got['pro']['i2v']}", f"@tts        -> {got['pro']['tts']}",
                f"@music      -> {got['pro']['music']}"))
    run("models match: the user's own models", "models.py", "match", "Kling 3 Pro", "Sora 2", "eleven labs v4",
        "--project", root, expect=('"Kling 3 Pro" — AVAILABLE', '"Sora 2" — NOT AVAILABLE', "elevenlabs-tts-v4",
                                   "i2v=kling-v3-pro-image-to-video", "tts=elevenlabs-tts-v4-turbo",
                                   "instead of `elevenlabs-tts-v4` by default"))
    r = run("models recommend never offers ElevenLabs v4 (v4 Turbo instead)", "models.py", "recommend", "--project", root,
            "--jobs", "tts", "--cache", root / "models.json", expect=("elevenlabs-tts-v4-turbo",))
    check("ElevenLabs v4 is not among the voice options", "`elevenlabs-tts-v4`" not in r.stdout)
    run("choosing ElevenLabs v4 explicitly warns", "models.py", "choose", "--project", root, "tts=elevenlabs-tts-v4",
        expect=("is never the default", "elevenlabs-tts-v4-turbo"))
    run("models cost: the total before anything is made", "models.py", "cost", "--project", root, "--videos", "2",
        expect=("QUOTE:", "| **Total** |", "Budget:"))
    run("tiers without the dataset: everything on the estimate, said plainly", "models.py", "tiers", "--project", root,
        "--ratings", "none", expect=("No leaderboard ratings this time", "estimated, without independent ratings"))
    # Verify Tokentide Pareto API drives all tiers dynamically (Max >=1080p picks Kling 4.5 Preview, Pro picks Muse Video 2, 🆕 surfaces Seedance 2.6 Flash).
    STATE["serve_pareto"] = True
    try:
        pareto_root = root.parent / "pareto_proj"
        run("init pareto check project", "init_project.py", "Pareto Check", "--root", pareto_root)
        run("models tiers with Tokentide Pareto API (incl. live TTS, music Elo, >=1080p Max & new releases)", "models.py", "tiers",
            "--project", pareto_root, "--refresh-ratings",
            expect=("Tokentide daily Pareto API", "Pareto #", "Rated by Tokentide Pareto frontier",
                    "Newly released on Tokentide", "Seedance 2.6 Flash"))
        pt = common.load_json(pareto_root / "model_tiers.json")
        check("Tokentide Pareto API drives video (Max >=1080p = Kling 4.5 Preview), image, edit, TTS & music dynamically",
              pt["jobs"]["i2v"].get("rating_source") == "pareto"
              and pt["jobs"]["keyframe"].get("rating_source") == "pareto"
              and pt["jobs"]["scene"].get("rating_source") == "pareto"
              and pt["jobs"]["tts"].get("rating_source") == "pareto"
              and pt["jobs"]["tts"].get("basis") == "leaderboard"
              and pt["jobs"]["music"].get("rating_source") == "pareto"
              and pt["jobs"]["music"].get("basis") == "leaderboard"
              and pt["jobs"]["sfx"].get("rating_source") == "estimated"
              and pt["tiers"]["essential"]["models"].get("i2v") == "muse-video-2-image-to-video"
              and pt["tiers"]["max"]["models"].get("i2v") == "kling-v4-5-preview-image-to-video"
              and pt["tiers"]["max"].get("video_resolution") == "1080p"
              and pt["tiers"]["essential"]["models"].get("r2v") == "muse-video-2-reference-to-video"
              and pt["tiers"]["pro"]["models"].get("tts") == "elevenlabs-tts-v4-turbo"
              and pt["tiers"]["pro"]["models"].get("music") == "lyria-3-pro"
              and pt["tiers"]["max"]["models"].get("music") == "elevenlabs-music-v2-5"
              and any(nr["id"] == "seedance-2-6-flash-image-to-video-basic" for nr in (pt.get("new_releases") or [])),
              json.dumps({"tiers": {k: v["models"] for k, v in pt["tiers"].items()}, "new": pt.get("new_releases")}))
        i2v_rated = {d["id"]: d for d in pt["jobs"]["i2v"]["rated"]}
        check("Pareto quality rank orders highest Elo #1 while preserving frontier_rank",
              i2v_rated["kling-v4-5-preview-image-to-video"]["lb_rank"] == 1
              and i2v_rated["kling-v4-5-preview-image-to-video"]["pareto_rank"] == 3
              and i2v_rated["muse-video-2-image-to-video"]["pareto_rank"] == 2
              and any(o["id"] == "kling-v4-5-preview-image-to-video" and o.get("default")
                      for o in (pt.get("max_sota_video") or []))
              and any(o["id"] == "lyria-3-pro" and o.get("quality_elo") == 1195.0 and o.get("is_pareto")
                      for o in (pt.get("max_sota_music") or [])),
              json.dumps({"i2v": i2v_rated, "sota_vid": pt.get("max_sota_video"), "sota_music": pt.get("max_sota_music")}))
    finally:
        STATE["serve_pareto"] = False
    run("models choose", "models.py", "choose", "--project", root, "keyframe=nano-banana-pro-edit", "scene=seedream-v5-pro",
        "i2v=kling-v3-pro-image-to-video", "i2v_audio=seedance-2-5-image-to-video-basic", "tts=elevenlabs-tts-v4-turbo",
        "music=lyria-3-pro", "sfx=elevenlabs-sound-effects-v2")
    run("bg-remove", "image.py", "bg-remove", "--image", root / "assets/product/front.jpg", "--out",
        root / "assets/product/front_cutout.png")
    run("scene generate x2 (@scene)", "image.py", "generate", "--model", "@scene", "--prompt", "empty marble counter, morning light",
        "--n", "2", "--out", root / "assets/scenes/counter")
    common.save_json(spec, SPEC)
    run("keyframes (429 retry + pacing)", "image.py", "keyframes", "--spec", spec)
    run("select keyframe s1", "image.py", "select", "--spec", spec, "--shot", "s1", "--k", "1")
    run("select keyframe s2", "image.py", "select", "--spec", spec, "--shot", "s2", "--k", "2")
    run("video dry-run quote", "video.py", "run", "--spec", spec, "--dry-run")
    run("video run (slots=2, waves, no download_url)", "video.py", "run", "--spec", spec, "--max-inflight", "2",
        "--poll-seconds", "60", "--interval", "0.3")
    run("video select s1", "video.py", "select", "--spec", spec, "--shot", "s1", "--take", "1")
    run("video select s2", "video.py", "select", "--spec", spec, "--shot", "s2", "--take", "2")
    audio_before = len(STATE["audio_bodies"])
    run("music generation (Lyria 3 Pro auto anti-vocal guard + prompt duration cue)", "audio.py", "music",
        "--spec", spec, "--poll-seconds", "60", "--interval", "0.3",
        expect=("appended anti-vocal guard", "duration cue"))
    run("sfx generation (ElevenLabs SFX v2 auto native loop on ambience bed)", "audio.py", "sfx",
        "--spec", spec, "--poll-seconds", "60", "--interval", "0.3",
        expect=("enabling native loop=true", "[loop]"))
    sent_audio = STATE["audio_bodies"][audio_before:]
    lyria_req = next((x for x in sent_audio if x.get("model") == "lyria-3-pro"), {})
    amb_req = next((x for x in sent_audio if x.get("model") == "elevenlabs-sound-effects-v2" and x.get("loop") is True), None)
    check("Lyria 3 Pro omits duration_seconds/force_instrumental and embeds guard; ElevenLabs SFX v2 sends loop=true on ambience",
          bool(lyria_req) and "duration_seconds" not in lyria_req and "force_instrumental" not in lyria_req
          and "no vocals" in lyria_req.get("prompt", "").lower() and "approximately 15 seconds" in lyria_req.get("prompt", "")
          and amb_req is not None,
          json.dumps(sent_audio))
    run("sfx rejects prompts over ElevenLabs SFX v2 450-char limit", "audio.py", "sfx",
        "--model", "elevenlabs-sound-effects-v2", "--prompt", "x" * 460, "--out", root / "assets/sfx/too_long.mp3",
        ok=(1,), expect=("limit is 450",))
    run("check-instrumental PASS on clean Lyria cue", "audio.py", "check-instrumental", "--spec", spec,
        expect=("PASS", "0 vocal word(s)"))
    STATE["music_has_vocals"] = True
    run("check-instrumental FAIL when vocals leak into instrumental", "audio.py", "check-instrumental", "--spec", spec,
        ok=(1,), expect=("FAIL", "vocal word(s) detected"))
    STATE["music_has_vocals"] = False
    run("voice cloning refused (not offered)", "audio.py", "clone", "--file", root / "assets/product/front.jpg",
        "--name", "x", "--i-have-consent", ok=(2,))
    run("voices (incl. queued voice models)", "audio.py", "voices", "--cache", root / "models.json",
        expect=("elevenlabs-tts-v4-turbo: 3 voices", "tts-kokoro: 4 voices", "language_code ok"), absent=("elevenlabs-music:",))
    run("tts via /audio/speech", "audio.py", "tts", "--text", "Stop scrolling.", "--model", "tts-kokoro", "--voice",
        "af_sky", "--out", root / "audio/kokoro_check.mp3")
    # Verify dialect-aware voice selection & language_code forwarding
    import audio as A
    check("normalize_locale canonicalizes BCP-47 dialect tags (en_uk -> en-GB, es_es -> es-ES)",
          A.normalize_locale("en_uk") == "en-GB" and A.normalize_locale("es_es") == "es-ES"
          and A.normalize_locale("pt-br") == "pt-BR")
    kokoro_m = next(x for x in MODELS if x["id"] == "tts-kokoro")
    check("Kokoro picks dialect-matched voices for en-GB (bf_emma) and es-ES (ef_dora) instead of af_sky",
          A._pick_voice(kokoro_m, None, locale="en-GB") == "bf_emma"
          and A._pick_voice(kokoro_m, None, locale="es-ES") == "ef_dora")
    audio_q_before = len(STATE["audio_bodies"])
    run("tts forwards language_code when model supports_language_code=true", "audio.py", "tts",
        "--text", "Hola desde Madrid.", "--model", "tts-xai-v1-studio", "--locale", "es-ES",
        "--out", root / "audio/xai_es.mp3", "--interval", "0.3", expect=("locale=es-ES",))
    xai_body = STATE["audio_bodies"][audio_q_before]
    check("queued TTS request sent language_code='es-ES' for supports_language_code model",
          xai_body.get("model") == "tts-xai-v1-studio" and xai_body.get("language_code") == "es-ES", str(xai_body))
    run("tts via a queued voice model (wrong voice -> its default, reports no speed control)", "audio.py", "tts",
        "--spec", spec, "--interval", "0.3", expect=("voice 'af_sky' is not offered", "words/s", "no native speed control"))
    run("tts via queued voice model accepts custom ElevenLabs voice ID", "audio.py", "tts",
        "--text", "Stop scrolling.", "--model", "elevenlabs-tts-v4-turbo", "--voice", "21m00Tcm4TlvDq8ikWAM",
        "--out", root / "audio/custom_voice.mp3", "--interval", "0.3", absent=("is not offered",))
    check("the spec records the voice-over", common.load_json(spec)["voiceover"].get("file", "").endswith("v01_vo.mp3")
          and common.load_json(spec)["voiceover"].get("voice") == "Aria")
    check_paid_jobs(run, check, env, work, root)
    run("transcribe+align (defaults to elevenlabs/scribe-v2)", "audio.py", "transcribe", "--spec", spec,
        expect=("tokentide:elevenlabs/scribe-v2+script",), absent=("WARNING:",))

    # Studio score chaining (Vocal-Pocket EQ + verified silence hit) & VO-p95 SFX calibration.
    cue1 = root / "assets/music/v01_music.mp3"
    cue2 = root / "assets/music/cue2.mp3"
    shutil.copyfile(cue1, cue2)
    run("audio score chains multi-act cues with Vocal-Pocket EQ and verified silence hit", "audio.py", "score",
        "--spec", spec, "--cues", f"{cue1}:s1,{cue2}:s2:+1.5", "--silence-hit", "s2", "--silence-duration", "1.2",
        "--out", root / "assets/music/v01_score.m4a",
        expect=("pocket_eq=on", "Silence hit VERIFIED"))
    check("audio score updates spec music.file and clears music.vocal_pocket to prevent double EQ",
          common.load_json(spec)["music"].get("file", "").endswith("v01_score.m4a")
          and common.load_json(spec)["music"].get("vocal_pocket") is False)
    run("audio sfx-prep calibrates SFX to VO p95, shapes ambience bed & passes audit", "audio.py", "sfx-prep",
        "--spec", spec, expect=("Calibrating SFX to voice p95", "ambience", "editorial", "OK:"))
    check("sfx-prep preserves untouched raw originals in assets/sfx/raw/",
          (root / "assets/sfx/raw/v01_sfx0.mp3").is_file() and (root / "assets/sfx/raw/v01_sfx1.mp3").is_file())

    # Item 2: words.json boundaries land inside detected silences; private-key fallback to Parakeet warns on drift.
    import audio as A  # noqa: E402
    words_json = common.load_json(root / "captions/v01_words.json")
    sil_issues = A.check_word_silences(root / "audio/v01_vo.mp3", words_json["words"])
    check("words.json boundaries land inside detected silences", not sil_issues, str(sil_issues))
    STATE["block_scribe"] = True
    (work / "_script.txt").write_text(SPEC["voiceover"]["script"], encoding="utf-8")
    run("transcribe falls back to Parakeet on 403 and warns on silence drift", "audio.py", "transcribe",
        "--file", root / "audio/v01_vo.mp3", "--out", root / "captions/v01_parakeet_words.json",
        "--script-file", work / "_script.txt",
        expect=("falling back to nvidia/parakeet-tdt-0.6b-v3", "WARNING:", "long silence(s)"))
    STATE["block_scribe"] = False

    # Item 1: pace lengthens only silent pauses; every voiced sample is bit-for-bit identical to input PCM.
    paced_wav = root / "audio/v01_vo_paced.wav"
    paced_words = root / "captions/v01_paced_words.json"
    run("audio pace brings VO into target w/s without stretching", "audio.py", "pace",
        "--file", root / "audio/v01_vo.mp3", "--words", root / "captions/v01_words.json",
        "--out", paced_wav, "--words-out", paced_words, "--target-wps", "2.0", expect=("words/s",))
    in_pcm, in_sr, in_ch = A.read_pcm(root / "audio/v01_vo.mp3")
    out_pcm, out_sr, out_ch = A.read_pcm(paced_wav)
    in_runs = A.silent_runs_pcm(in_pcm, in_sr, in_ch, threshold_db=-60.0, min_ms=120.0)
    # Extract voiced spans between silent runs in the input and verify every voiced sample matches verbatim in output.
    in_nf = len(in_pcm) // in_ch
    voiced_in, cur = [], 0
    for r0, r1 in in_runs:
        if r0 > cur:
            voiced_in.append((cur, r0))
        cur = r1
    if in_nf > cur:
        voiced_in.append((cur, in_nf))
    out_runs = A.silent_runs_pcm(out_pcm, out_sr, out_ch, threshold_db=-60.0, min_ms=120.0)
    out_nf = len(out_pcm) // out_ch
    voiced_out, cur = [], 0
    for r0, r1 in out_runs:
        if r0 > cur:
            voiced_out.append((cur, r0))
        cur = r1
    if out_nf > cur:
        voiced_out.append((cur, out_nf))
    identical = (in_sr == out_sr and in_ch == out_ch and len(voiced_in) == len(voiced_out) and len(voiced_in) >= 2 and
                 all(in_pcm[a * in_ch : b * in_ch] == out_pcm[c * out_ch : d * out_ch]
                     for (a, b), (c, d) in zip(voiced_in, voiced_out)))
    p_words = common.load_json(paced_words)
    p_wps = len(p_words["words"]) / p_words["duration"]
    check("paced VO has identical voiced samples and hits target wps",
          identical and abs(p_wps - 2.0) < 0.05 and not A.check_word_silences(paced_wav, p_words["words"]),
          f"identical={identical}, wps={p_wps:.2f}, v_in={len(voiced_in)}, v_out={len(voiced_out)}")

    # Item 3: silence-snapped speech split/trim + hot-edge abort check.
    run("audio split snaps cuts to real silences", "audio.py", "split",
        "--file", root / "audio/v01_vo.mp3", "--cuts", "1.25,2.75", "--out-dir", root / "audio/pieces",
        expect=("edges=",))
    run("audio split aborts when no silence near cut (refuses mid-word cut)", "audio.py", "split",
        "--file", root / "audio/v01_vo.mp3", "--cuts", "0.55", "--max-drift", "0.2",
        "--out-dir", root / "audio/pieces_bad", ok=(1,), expect=("refusing to cut mid-word",))
    hot_ok = False
    try:
        A.check_speech_edges(in_pcm[: int(0.3 * in_sr) * in_ch], in_sr, in_ch)
    except ValueError:
        hot_ok = True
    check("check_speech_edges aborts on hot (> -50 dBFS) speech edge", hot_ok)

    # Item 5: model_spec-driven music/sfx body builder.
    m_lyria = {"id": "lyria-3-pro", "model_spec": {"pricing": {"generation": {"usd": 0.1}}, "supports_force_instrumental": False}}
    m_mm = {"id": "minimax-music-v26", "model_spec": {"pricing": {"generation": {"usd": 0.18}}, "supports_force_instrumental": True}}
    m_ace = {"id": "ace-step-15", "model_spec": {"duration_options": [60, 90, 120], "min_duration": 60, "max_duration": 210,
                                                 "supports_force_instrumental": False}}
    m_sonilo = {"id": "sonilo-v1-1-music", "model_spec": {"min_duration": 1, "max_duration": 600, "supports_force_instrumental": False}}
    check("music/sfx model_spec duration & instrumental rules",
          common.audio_duration_for(m_lyria, 20) is None and not common.audio_supports_instrumental(m_lyria)
          and common.audio_duration_for(m_mm, 20) is None and common.audio_supports_instrumental(m_mm)
          and common.audio_duration_for(m_ace, 20) == 60 and not common.audio_supports_instrumental(m_ace)
          and common.audio_duration_for(m_sonilo, 20) == 20 and not common.audio_supports_instrumental(m_sonilo))

    # Item 6: loudnorm dynamic fallback -> constant gain + true-peak alimiter (voice-only normalization).
    peaky = work / "peaky_vo.wav"
    ff(["-f", "lavfi", "-i",
        "aevalsrc=0.06*sin(2*PI*220*t)+0.85*sin(2*PI*440*t)*lt(mod(t\\,2.0)\\,0.03):s=48000:d=6.0",
        "-c:a", "pcm_s16le", peaky])
    norm_out = work / "peaky_vo_norm.wav"
    r_nm = run("audio normalize detects loudnorm dynamic fallback -> gain+alimiter", "audio.py", "normalize",
               "--file", peaky, "--out", norm_out, "--lufs", "-14", "--true-peak", "-1.5",
               expect=("gain+alimiter",))
    import assemble as ASM  # noqa: E402
    ln_peaky = ASM.loudness(norm_out) or {}
    check("gain+alimiter keeps true peak <= -1.0 dBTP", common._f(ln_peaky.get("input_tp"), 0.0) <= -1.0, str(ln_peaky))

    run("captions", "captions.py", "--spec", spec)
    run("assemble master (generated music + sfx)", "assemble.py", "--spec", spec)
    r_json = common.load_json(root / "renders/v01_render.json")
    check("render.json records canvas and loudness path",
          r_json.get("canvas", {}).get("width") == 1080 and bool(r_json.get("loudness_path_master")), str(r_json.get("canvas")))
    run("qa check", "qa.py", "check", root / "renders/v01_master.mp4", "--spec", spec)
    check("master review includes edit points", (root / "qa/v01_master_motion/motion.json").is_file())
    # One white frame on gray, then a deliberate hard cut to black. Only the flash is suspect.
    ff(["-f", "lavfi", "-i", "color=gray:s=160x90:r=24:d=2,drawbox=c=white:t=fill:enable='eq(n,12)',"
        "drawbox=c=black:t=fill:enable='gte(n,24)'", "-an", media / "flash.mp4"])
    motion = work / "motion"
    run("qa motion", "qa.py", "motion", media / "flash.mp4", "--at", "0,1.0,1.95", "--out", motion)
    measured = common.load_json(motion / "motion.json", default={})
    check("motion finds single-frame flash and holds, spares hard cut",
          measured.get("brief_changes") == [0.5] and bool(measured.get("near_still")))
    events = measured.get("events", [])
    check("motion strips include real edge frames without padding the timestamps",
          [e["frame"] for e in events] == [0, 12, 24, 47] and len(events[2]["frame_times"]) == 6 and
          all((motion / e["sheet"]).is_file() for e in events))
    run("qa frames", "qa.py", "frames", root / "renders/v01_master.mp4", "--every", "1")
    run("qa safezone", "qa.py", "safezone", root / "renders/v01_master.mp4", "--t", "1.0")

    # Item 7 + Item 1d: 16:9 canvas (1920x1080) + slowed clip mutes native audio by default.
    spec16 = common.load_json(spec)
    spec16["id"] = "v16"
    spec16["canvas"] = "16:9"
    spec16["aspect_ratio"] = "16:9"
    spec16["shots"][1]["edit"]["speed"] = 0.8
    spec16_path = root / "briefs/v16.json"
    common.save_json(spec16_path, spec16)
    run("captions 16:9 (PlayRes 1920x1080)", "captions.py", "--spec", spec16_path)
    ass16 = (root / "captions/v16.ass").read_text(encoding="utf-8")
    check("16:9 captions set PlayResX/Y 1920x1080", "PlayResX: 1920" in ass16 and "PlayResY: 1080" in ass16)
    run("assemble 16:9 master + slowed clip mutes native audio", "assemble.py", "--spec", spec16_path,
        expect=("1920x1080", "muting native clip audio by default"))
    info16 = common.probe(root / "renders/v16_master.mp4")
    check("16:9 master is 1920x1080", (info16["width"], info16["height"]) == (1920, 1080), str(info16))
    run("qa check 16:9", "qa.py", "check", root / "renders/v16_master.mp4", "--spec", spec16_path)
    run("qa safezone 16:9", "qa.py", "safezone", root / "renders/v16_master.mp4", "--t", "1.0", expect=("16:9 1920x1080",))
    run("qa vision (mock)", "qa.py", "vision", "--images", root / "keyframes/v01_s1_k1.png", "--reference",
        root / "assets/product/front.jpg")

    # Universal visual grounding tests: project folders, person/subject fidelity, 3+ multi-edit, R2V encoding,
    # still-image shots with focal Ken Burns & blur/contain fit, mode-aware vision QA, and YouTube/personal packaging.
    check("init_project creates universal grounding folders",
          all((root / d).is_dir() for d in ("assets/people", "assets/captures", "assets/references", "assets/footage")))
    (root / "assets/people/a").mkdir(parents=True, exist_ok=True)
    (root / "assets/people/b").mkdir(parents=True, exist_ok=True)
    ff(["-f", "lavfi", "-i", "testsrc2=size=800x1000:rate=1", "-frames:v", "1", root / "assets/people/a/front.jpg"])
    ff(["-f", "lavfi", "-i", "testsrc2=size=800x1000:rate=1", "-frames:v", "1", root / "assets/people/b/front.jpg"])
    ff(["-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=1", "-frames:v", "1", root / "assets/captures/01_screen.png"])
    ff(["-f", "lavfi", "-i", "testsrc2=size=600x900:rate=1", "-frames:v", "1", root / "assets/references/vertical_photo.jpg"])
    import image as IMG  # noqa: E402
    import video as VID  # noqa: E402
    check("fidelity auto-inference: people -> person, product -> product, other -> subject",
          IMG.infer_fidelity({}, [root / "assets/people/a/front.jpg"]) == "person"
          and IMG.infer_fidelity({}, [root / "assets/product/front.jpg"]) == "product"
          and IMG.infer_fidelity({}, [root / "assets/references/vertical_photo.jpg"]) == "subject"
          and "facial features" in IMG.add_fidelity("Standing in sunlight", "person")
          and "product" not in IMG.add_fidelity("Standing in sunlight", "person").lower())
    check("fidelity clauses never inject Photorealistic into stylized prompts",
          "photorealistic" not in IMG.FIDELITY.lower()
          and "photorealistic" not in IMG.FIDELITY_SUBJECT.lower()
          and "photorealistic" not in IMG.add_fidelity("2D gouache editorial illustration", "subject").lower()
          and "photorealistic" not in IMG.add_fidelity("Flat gouache bottle illustration", "product").lower())
    # 2K/4K lossless PNG default + spec-level format/output_format & enhance_prompt forwarding.
    fmt_spec_path = root / "briefs/v_fmt.json"
    common.save_json(fmt_spec_path, {
        "id": "vfmt", "title": "Format and quality check", "aspect_ratio": "16:9",
        "shots": [
            {"id": "s1", "keyframe": {"mode": "generate", "model": "seedream-v5-pro", "prompt": "gouache city",
                                      "resolution": "2K", "enhance_prompt": True}},
            {"id": "s2", "keyframe": {"mode": "edit", "model": "nano-banana-pro-edit",
                                      "inputs": ["assets/references/vertical_photo.jpg"],
                                      "prompt": "editorial ink", "resolution": "2K"}},
            {"id": "s3", "keyframe": {"mode": "multi-edit", "model": "nano-banana-pro-edit",
                                      "inputs": ["assets/scenes/counter_k1.png", "assets/references/vertical_photo.jpg"],
                                      "prompt": "editorial ink", "resolution": "1K", "output_format": "webp"}},
        ],
    })
    fmt_spec = common.Spec(fmt_spec_path)
    _, b_gen = IMG.keyframe_jobs(fmt_spec, fmt_spec.shot("s1"), 1)
    _, b_ed = IMG.keyframe_jobs(fmt_spec, fmt_spec.shot("s2"), 1)
    _, b_me = IMG.keyframe_jobs(fmt_spec, fmt_spec.shot("s3"), 1)
    check("keyframe_jobs defaults 2K to png and forwards format/output_format & enhance_prompt",
          b_gen.get("format") == "png" and b_gen.get("enhance_prompt") is True
          and b_ed.get("output_format") == "png" and b_me.get("output_format") == "webp"
          and "photorealistic" not in b_ed["prompt"].lower(),
          f"gen={b_gen.get('format')}/{b_gen.get('enhance_prompt')} ed={b_ed.get('output_format')} me={b_me.get('output_format')}")
    # Single 2K PNG (2752x1536) under 4.3 MB is NOT downscaled by encode_image().
    wide_png = root / "assets/references/wide_2k.png"
    ff(["-f", "lavfi", "-i", "color=c=#336699:s=2752x1536:d=1", "-frames:v", "1", wide_png])
    enc_2k = base64.b64decode(api.encode_image(wide_png))
    check("encode_image preserves 2K (2752x1536) PNG without silent downscaling",
          enc_2k == wide_png.read_bytes(), f"orig={wide_png.stat().st_size} enc={len(enc_2k)}")
    # Multi-reference >4.5 MB PNGs route through encrypted LPL without downscaling.
    big1 = root / "assets/references/big1.png"
    big2 = root / "assets/references/big2.png"
    raw_wide = wide_png.read_bytes()
    padded = raw_wide + b"\x00" * max(0, 2_200_000 - len(raw_wide))
    big1.write_bytes(padded)
    big2.write_bytes(padded)
    lpl_before = len(STATE["lpl_used"])
    run("image multi-edit (>4.5 MB PNGs use encrypted Large Payload Lane)", "image.py", "multi-edit",
        "--model", "@keyframe", "--images", big1, big2, "--resolution", "2K", "--enhance-prompt",
        "--prompt", "2D gouache composite", "--out", root / "keyframes/lpl_multi")
    lpl_hit = STATE["lpl_used"][lpl_before:]
    last_img_path, last_img_body = STATE["image_bodies"][-1]
    check("multi-edit LPL uploaded both untouched files and sent output_format=png + enhance_prompt=True",
          len(lpl_hit) == 1 and lpl_hit[0]["count"] == 2
          and lpl_hit[0]["files"][0]["bytes"] == big1.stat().st_size
          and last_img_path == "/image/multi-edit"
          and last_img_body.get("output_format") == "png"
          and last_img_body.get("enhance_prompt") is True,
          f"lpl={lpl_hit} body={last_img_body}")
    # When LPL is unavailable on a deployment (503), image.py falls back gracefully to resized direct payload.
    STATE["lpl_disabled"] = True
    run("image multi-edit falls back gracefully when LPL returns 503", "image.py", "multi-edit",
        "--model", "@keyframe", "--images", big1, big2, "--resolution", "2K",
        "--prompt", "2D gouache composite fallback", "--out", root / "keyframes/lpl_fallback",
        expect=("falling back to resized direct payload",))
    STATE["lpl_disabled"] = False
    run("image multi-edit (3 inputs, person fidelity)", "image.py", "multi-edit", "--model", "@keyframe",
        "--images", root / "assets/scenes/counter_k1.png", root / "assets/people/a/front.jpg", root / "assets/people/b/front.jpg",
        "--prompt", "Place subjects from images 2 and 3 into image 1", "--out", root / "keyframes/multi_people")
    r2v_spec_path = root / "briefs/v_r2v.json"
    common.save_json(r2v_spec_path, {
        "id": "vr2v", "title": "R2V encoding check", "aspect_ratio": "16:9", "platforms": ["personal"],
        "shots": [{"id": "s1", "video": {
            "model": "kling-o3-pro-reference-to-video", "prompt": "gentle push-in", "duration": "5s",
            "reference_images": ["assets/people/a/front.jpg", "assets/people/b/front.jpg"],
            "elements": [{"frontal_image_url": "assets/people/a/front.jpg", "reference_image_urls": ["assets/people/b/front.jpg"]}],
        }}]
    })
    r2v_body, _ = VID.build_job(common.Spec(r2v_spec_path), common.Spec(r2v_spec_path).shot("s1"), common.load_models(root))
    check("video.py encodes local reference_images and nested elements into data URLs",
          len(r2v_body.get("reference_image_urls", [])) == 2
          and all(str(u).startswith("data:image/") for u in r2v_body["reference_image_urls"])
          and str(r2v_body["elements"][0]["frontal_image_url"]).startswith("data:image/")
          and str(r2v_body["elements"][0]["reference_image_urls"][0]).startswith("data:image/"))
    still_spec_path = root / "briefs/v_still.json"
    common.save_json(still_spec_path, {
        "id": "vstill", "title": "Real UI & photo walkthrough", "canvas": "16:9", "target_duration_s": 5,
        "platforms": ["youtube", "personal"],
        "shots": [
            {"id": "s1", "image": "assets/captures/01_screen.png",
             "edit": {"duration": 2.5, "fit": "cover", "zoom": {"type": "push", "amount": 0.22, "x": 0.78, "y": 0.30}}},
            {"id": "s2", "keyframe": {"mode": "file", "inputs": ["assets/references/vertical_photo.jpg"]},
             "edit": {"duration": 2.5, "fit": "blur", "zoom": "pan-up", "transition": "fade"}},
        ],
        "voiceover": {"enabled": False},
        "captions": {"enabled": False},
        "packaging": {
            "keywords": ["walkthrough"],
            "youtube": {"title": "Complete walkthrough guide", "description": "Step-by-step walkthrough.",
                        "chapters": ["0:00 Overview", "0:02 Details"], "tags": ["guide", "tutorial"],
                        "pinned_comment": "Try it here"},
            "personal": {"notes": "Clean 16:9 master for direct sharing."},
        },
        "disclosure": {"ai_generated": False},
    })
    run("keyframes auto-selects file mode shots", "image.py", "keyframes", "--spec", still_spec_path, expect=("selected",))
    run("assemble still-image spec (focal Ken Burns + blur fit + string transition)", "assemble.py", "--spec", still_spec_path,
        expect=("1920x1080",))
    still_info = common.probe(root / "renders/vstill_master.mp4")
    check("still-image master renders exact 16:9 duration",
          (still_info["width"], still_info["height"]) == (1920, 1080) and 4.0 <= still_info["duration"] <= 5.5, str(still_info))
    run("qa check still-image 16:9", "qa.py", "check", root / "renders/vstill_master.mp4", "--spec", still_spec_path)
    run("qa vision auto-detects people mode", "qa.py", "vision", "--images", root / "keyframes/multi_people.png",
        "--reference", root / "assets/people/a/front.jpg", expect=("[people]",))
    run("qa vision explicit app mode", "qa.py", "vision", "--mode", "app", "--images", root / "assets/captures/01_screen.png",
        expect=("[app]",))
    run("package supports youtube and personal delivery", "package.py", "--spec", still_spec_path,
        expect=("vstill_youtube.md", "vstill_personal.md"))
    check("youtube package writes title, chapters and pinned comment",
          "## Chapters" in (root / "post/vstill_youtube.md").read_text(encoding="utf-8")
          and "Pinned comment" in (root / "post/vstill_youtube.md").read_text(encoding="utf-8"))

    run("package", "package.py", "--spec", spec)
    v01_posting = json.loads((root / "post/v01_posting.json").read_text(encoding="utf-8"))
    v01_receipt = (v01_posting.get("share_receipt") or {}).get("text", "")
    v01_md = (root / "post/v01_tiktok.md").read_text(encoding="utf-8") if (root / "post/v01_tiktok.md").is_file() else ""
    check("package writes optional Share Receipt without Venice or TokenTide branding",
          "Tokentide Cinema Studio" in v01_receipt
          and "venice" not in v01_receipt.lower()
          and "TokenTide" not in v01_receipt
          and (not v01_md or "## Share Receipt (optional)" in v01_md))
    run("models show: accepted values", "models.py", "show", "minimax-h3-max-image-to-video", "--cache",
        root / "models.json", expect=("Accepted values", "resolution: 768p, 1080p", "duration: 6s, 10s"))
    run("quote: a rejected value names the parameter and the accepted values", "video.py", "quote", "--model",
        "minimax-h3-max-image-to-video", "--duration", "6s", "--resolution", "720p", "--models", root / "models.json",
        ok=(1,), expect=("resolution must be one of 768p, 1080p", "rejected: resolution=\"720p\"",
                         "accepted: 768p, 1080p"))
    run("metrics template", "metrics.py", "template", "--out", root / "logs/perf_test.csv")
    with open(root / "logs/perf_test.csv", "a", encoding="utf-8") as fh:
        fh.write("tt_002,v02,tiktok,2026-11-04 19:00,72,12,900,880,3.1,9,31,20,2,1,,3,1,10,,B-callout,myth-bust,edu,\n")
        fh.write("tt_003,v03,tiktok,2026-11-05 19:00,72,14,20000,19000,8.4,32,66,1500,120,400,,300,210,900,,C-pov,pov,story,\n")
    run("metrics analyze", "metrics.py", "analyze", "--csv", root / "logs/perf_test.csv")
    r = run("budget (exact charges + live account)", "budget.py", "--project", root, "--live")
    print("\n".join(r.stdout.splitlines()[:4]))

    # Tokentide Cinema Studio HTML artifact + continuous SSE/HTTP bridge end-to-end tests.
    import urllib.error as _uerr
    import urllib.parse as _uparse
    import urllib.request as _ureq

    st_start = run("studio start (--no-open)", "studio.py", "start", "--project", root, "--step", "brief", "--no-open",
                   expect=('"ok": true', '"url":'))
    st_info = json.loads(st_start.stdout)
    st_url = st_info["url"]
    st_parsed = _uparse.urlsplit(st_url)
    st_base = f"{st_parsed.scheme}://{st_parsed.netloc}"
    st_tok = _uparse.parse_qs(st_parsed.query)["t"][0]

    def _st_req(method, path, body=None, headers=None, expect_status=200):
        hdrs = dict(headers or {})
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        req = _ureq.Request(st_base + path, data=data, headers=hdrs, method=method)
        try:
            with _ureq.urlopen(req, timeout=5) as resp:
                return resp.status, resp.read(), dict(resp.headers)
        except _uerr.HTTPError as e:
            return e.code, e.read(), dict(e.headers)

    c_no_tok, _, _ = _st_req("GET", "/")
    check("studio blocks unauthenticated GET / (403)", c_no_tok == 403, f"got {c_no_tok}")
    c_trav, _, _ = _st_req("GET", f"/studio/file?p=../project.json&t={st_tok}")
    c_sec, _, _ = _st_req("GET", f"/studio/file?p=studio/server.json&t={st_tok}")
    check("studio blocks path traversal and internal server.json", c_trav == 404 and c_sec == 404,
          f"trav={c_trav} sec={c_sec}")
    c_html, b_html, _ = _st_req("GET", f"/?t={st_tok}")
    html_txt = b_html.decode("utf-8", "replace")
    check("studio serves Tokentide-branded HTML with injected boot state",
          c_html == 200 and "Tokentide Studio" in html_txt and "/*__TOKENTIDE_BOOT_JSON__*/null" not in html_txt)
    check("studio HTML includes hover help tooltips (incl. Low Tide trade-offs) & live duration summary",
          'id="help-popover"' in html_txt and "Low Tide Lane — Trade-offs" in html_txt
          and "blueprint-duration-panel" in html_txt and "btn-match-score" in html_txt)
    check("studio HTML includes prominent bilingual plain-language handoff notice & voice dialect selector on Act 1",
          'id="plain-lang-notice"' in html_txt and 'id="btn-brief-return-agent"' in html_txt
          and 'id="f-voice-locale"' in html_txt and "es-ES" in html_txt and "en-GB" in html_txt
          and "Prefer to describe what you need in plain English?" in html_txt
          and "¿Prefieres describir lo que necesitas en tus propias palabras?" in html_txt
          and 'onmouseover="this.play()"' not in html_txt)
    c_st, b_st, _ = _st_req("GET", f"/studio/state?t={st_tok}")
    snap = json.loads(b_st.decode("utf-8"))
    check("studio state includes live tiers, spend, folders & explained assets",
          c_st == 200 and snap.get("tiers") and len(snap.get("assets") or []) >= 8
          and all(a.get("title") and a.get("description") for a in snap["assets"])
          and any(a["rel_path"].endswith("v01_master.mp4") for a in snap["assets"]))
    c_rng, b_rng, h_rng = _st_req("GET", f"/studio/file?p=renders/v01_master.mp4&t={st_tok}",
                                  headers={"Range": "bytes=0-63"})
    check("studio serves video files with HTTP 206 Range support",
          c_rng == 206 and len(b_rng) == 64 and "bytes 0-63/" in h_rng.get("Content-Range", ""),
          f"status={c_rng} len={len(b_rng)}")
    c_rng_oob, _, h_rng_oob = _st_req("GET", f"/studio/file?p=renders/v01_master.mp4&t={st_tok}",
                                      headers={"Range": "bytes=99999999-"})
    check("studio returns HTTP 416 on unsatisfiable Range requests",
          c_rng_oob == 416 and "bytes */" in h_rng_oob.get("Content-Range", ""),
          f"status={c_rng_oob} cr={h_rng_oob.get('Content-Range')}")
    c_rp, b_rp, _ = _st_req("POST", "/studio/reprice",
                            {"tier": "max", "resolution": "1080p", "lane": "lowtide", "plan": {"videos": 1, "shots": 2}},
                            headers={"X-Studio-Token": st_tok})
    rp_json = json.loads(b_rp.decode("utf-8"))
    check("studio /studio/reprice computes itemized quote live",
          c_rp == 200 and rp_json.get("ok") and rp_json["quote"]["total_usd"] >= 0
          and len(rp_json["quote"].get("lines") or []) >= 1, str(rp_json)[:200])
    tiny_png_b64 = base64.b64encode((root / "assets/product/front.jpg").read_bytes()).decode("ascii")
    c_up_bad, _, _ = _st_req("POST", "/studio/upload",
                             {"category": "../evil", "filename": "x.png", "data_base64": tiny_png_b64},
                             headers={"X-Studio-Token": st_tok})
    c_up_sec, _, _ = _st_req("POST", "/studio/upload",
                             {"category": "references", "filename": "auth_token.json", "data_base64": tiny_png_b64},
                             headers={"X-Studio-Token": st_tok})
    c_up_ok, b_up_ok, _ = _st_req("POST", "/studio/upload",
                                  {"category": "references", "filename": "style_ref.jpg", "data_base64": tiny_png_b64},
                                  headers={"X-Studio-Token": st_tok})
    c_up_tt, _, _ = _st_req("POST", "/studio/upload",
                            {"category": "brand", "filename": "tokentide_logo.jpg", "data_base64": tiny_png_b64},
                            headers={"X-Studio-Token": st_tok})
    c_get_tt, _, _ = _st_req("GET", f"/studio/file?p=assets/brand/tokentide_logo.jpg&t={st_tok}")
    check("studio /studio/upload validates category/secrets and allows tokentide-named assets",
          c_up_bad == 400 and c_up_sec == 400 and c_up_ok == 200 and c_up_tt == 200 and c_get_tt == 200
          and (root / "assets/references/style_ref.jpg").is_file()
          and (root / "assets/brand/tokentide_logo.jpg").is_file(),
          f"bad={c_up_bad} sec={c_up_sec} ok={c_up_ok} tt={c_up_tt} get_tt={c_get_tt}")
    c_sel, b_sel, _ = _st_req("POST", "/studio/select",
                              {"tier": "pro", "canvas": "16:9", "resolution": "720p", "lane": "standard",
                               "platforms": ["youtube"], "voice_locale": "es-ES", "budget_usd": 60,
                               "creative_notes": "Clean crisp pace",
                               "auto_capture": {"enabled": True, "target": "https://tokentide.app",
                                                "instructions": "Landing hero and pricing tide chart"}},
                              headers={"X-Studio-Token": st_tok})
    meta_after = common.project_meta(root)
    check("studio /studio/select updates project.json & auto_capture & transitions to production",
          c_sel == 200 and json.loads(b_sel)["ok"] and meta_after.get("canvas") == "16:9"
          and (meta_after.get("auto_capture") or {}).get("enabled") is True
          and (meta_after.get("auto_capture") or {}).get("target") == "https://tokentide.app")
    run("studio wait --for selection returns approved choices & auto_capture immediately", "studio.py", "wait",
        "--project", root, "--for", "selection", "--timeout", "10",
        expect=('"event": "selection_submitted"', '"tier": "pro"', "Clean crisp pace",
                '"auto_capture":', "https://tokentide.app"))
    run("studio update pushes interactive keyframe checkpoint", "studio.py", "update",
        "--project", root, "--phase", "6", "--phase-status", "needs_input",
        "--headline", "Review hero keyframes",
        "--checkpoint-json", '{"id":"cp1","type":"keyframe_select","title":"Pick hero frame","shots":["s1"]}',
        expect=('"pushed": true', '"status": "checkpoint"'))
    c_cp, _, _ = _st_req("POST", "/studio/checkpoint", {"approved": True, "picks": {"s1": 2}, "note": "Frame 2 looks great"},
                         headers={"X-Studio-Token": st_tok})
    check("studio /studio/checkpoint resolves active checkpoint", c_cp == 200)
    run("studio wait --for checkpoint returns user picks", "studio.py", "wait",
        "--project", root, "--for", "checkpoint", "--checkpoint-id", "cp1", "--timeout", "10",
        expect=('"event": "checkpoint_resolved"', '"s1": 2', "Frame 2 looks great"))
    run("studio complete switches to Premiere & exports offline HTML", "studio.py", "complete",
        "--project", root, "--spec", spec, "--summary", "Broadcast master ready.",
        expect=('"step": "premiere"', "studio_premiere.html"))
    check("studio_premiere.html static archive exists and is self-contained",
          (root / "studio_premiere.html").is_file() and (root / "studio_premiere.html").stat().st_size > 20000)
    prem_html = (root / "studio_premiere.html").read_text(encoding="utf-8")
    check("studio_premiere.html includes Share Receipt card (EN/ES, X/Reddit/MD) with clean Tokentide copy",
          'id="btn-copy-share-receipt"' in prem_html
          and "buildShareReceipt" in prem_html
          and "official API list prices" in prem_html
          and "Compartir recibo de coste" in prem_html
          and "venice" not in prem_html.lower()
          and "TokenTide" not in prem_html)
    c_cl, b_cl, _ = _st_req("POST", "/studio/close", {"source": "selftest"}, headers={"X-Studio-Token": st_tok})
    check("studio /studio/close signals close cleanly", c_cl == 200 and json.loads(b_cl).get("closed") is True)
    run("studio wait --for close returns final summary & stops server", "studio.py", "wait",
        "--project", root, "--for", "close", "--timeout", "10",
        expect=('"event": "closed"', '"master_videos":', '"total_spent_usd":'))
    time.sleep(1.0)
    st_after = json.loads(run("studio status confirms server stopped", "studio.py", "status",
                              "--project", root, "--json").stdout)
    check("studio server shut down cleanly after close", st_after.get("running") is False, str(st_after))

    # Fallback resilience: if the HTML encounters a UI error or tab closes early, session control returns cleanly to the agent.
    (root / "studio/state.json").unlink(missing_ok=True)
    st_fb = json.loads(run("studio restart for error-fallback check", "studio.py", "start",
                           "--project", root, "--step", "brief", "--no-open").stdout)
    fb_u = _uparse.urlsplit(st_fb["url"])
    fb_base = f"{fb_u.scheme}://{fb_u.netloc}"
    fb_tok = _uparse.parse_qs(fb_u.query)["t"][0]
    fb_req = _ureq.Request(fb_base + "/studio/client-error",
                           data=json.dumps({"error": "Simulated render error"}).encode("utf-8"),
                           headers={"Content-Type": "application/json", "X-Studio-Token": fb_tok}, method="POST")
    with _ureq.urlopen(fb_req, timeout=5) as fb_resp:
        check("studio /studio/client-error triggers agent fallback", fb_resp.status == 200)
    run("studio wait returns fallback_to_agent immediately on UI error", "studio.py", "wait",
        "--project", root, "--for", "selection", "--timeout", "10",
        expect=('"event": "fallback_to_agent"', '"reason": "ui_error"', "Simulated render error"))

    # Plain-language handoff from Act 1 closes cleanly and returns control to the coding agent.
    time.sleep(0.5)
    (root / "studio/state.json").unlink(missing_ok=True)
    st_pl = json.loads(run("studio restart for plain-language handoff check", "studio.py", "start",
                           "--project", root, "--step", "brief", "--no-open").stdout)
    pl_u = _uparse.urlsplit(st_pl["url"])
    pl_base = f"{pl_u.scheme}://{pl_u.netloc}"
    pl_tok = _uparse.parse_qs(pl_u.query)["t"][0]
    pl_req = _ureq.Request(pl_base + "/studio/close",
                           data=json.dumps({"source": "plain_language_handoff"}).encode("utf-8"),
                           headers={"Content-Type": "application/json", "X-Studio-Token": pl_tok}, method="POST")
    with _ureq.urlopen(pl_req, timeout=5) as pl_resp:
        pl_body = json.loads(pl_resp.read().decode("utf-8"))
        check("studio /studio/close handles plain_language_handoff cleanly without premature premiere export",
              pl_resp.status == 200 and pl_body.get("closed") is True and pl_body.get("premiere_html") is None,
              str(pl_body))
    run("studio wait returns fallback_to_agent immediately on plain_language_handoff", "studio.py", "wait",
        "--project", root, "--for", "selection", "--timeout", "10",
        expect=('"event": "fallback_to_agent"', '"reason": "plain_language_handoff"', "plain language"))

    # After a plugin update the old Studio server keeps serving the old code (Claude Code keeps each version in its
    # own folder), so `start` replaces a server another version left running, on the same port and token so an open
    # tab reconnects by itself, and reuses a current one.
    import socket as _sock
    import studio as S  # noqa: E402
    time.sleep(0.8)
    (root / "studio/state.json").unlink(missing_ok=True)
    with _sock.socket(_sock.AF_INET, _sock.SOCK_STREAM) as s_:
        s_.bind(("127.0.0.1", 0))
        old_port = s_.getsockname()[1]
    old_tok = "0123456789abcdef" * 2
    old_srv = subprocess.Popen(
        [sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); import studio; "
         "studio.SERVER_VERSION = '0.0.1'; sys.argv = ['studio.py'] + sys.argv[2:]; studio.main()",
         str(HERE), "_serve", "--project", str(root), "--port", str(old_port), "--token", old_tok,
         "--step", "brief", "--lang", "en"],
        env=env, cwd=work, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline and (S._server_health({"port": old_port}) or {}).get("version") != "0.0.1":
        time.sleep(0.1)
    up = run("studio start replaces a server an older plugin version left running", "studio.py", "start",
             "--project", root, "--step", "brief", "--no-open",
             expect=('"restarted_for_update": true', '"previous_version": "0.0.1"'))
    up = json.loads(up.stdout) if up.returncode == 0 else {}
    try:
        old_exit = old_srv.wait(timeout=5)
    except subprocess.TimeoutExpired:
        old_srv.kill()
        old_exit = None
    now_health = S._server_health({"port": old_port}) or {}
    check("the replacement keeps the port and token, runs this version, and the old server exited",
          up.get("port") == old_port and f"t={old_tok}" in str(up.get("url")) and old_exit is not None
          and now_health.get("version") == common.skill_version() and now_health.get("script") == str(S.SCRIPT_PATH),
          f"up={up} exit={old_exit} health={now_health}")
    run("studio start reuses a server this version runs", "studio.py", "start", "--project", root, "--no-open",
        expect=('"reused": true', f'"version": "{common.skill_version()}"'))
    run("studio stop after the update check", "studio.py", "stop", "--project", root, expect=('"stopped": true',))

    import video as V  # noqa: E402  (fixed-audio models with audio_configurable=False drop 'audio' before queueing)
    fixed_audio_entry = {"id": "muse-video-2-image-to-video",
                         "model_spec": {"constraints": {"durations": ["4s", "5s"], "resolutions": ["720p"],
                                                        "aspect_ratios": ["9:16"], "audio": True,
                                                        "audio_configurable": False}}}
    b_fixed, w_fixed = V.validate({"model": "muse-video-2-image-to-video", "duration": "4s",
                                   "resolution": "720p", "aspect_ratio": "9:16", "audio": True,
                                   "prompt": "test"}, fixed_audio_entry)
    check("validate drops 'audio' when audio_configurable is false (avoids 400 retries)",
          "audio" not in b_fixed and any("not configurable" in w for w in w_fixed),
          f"body={b_fixed} warns={w_fixed}")

    # Rotation, revocation through the connection, re-linking with one approval, and the device flow.
    old_key = file_key()
    run("auth rotate (new key, old one ends)", "auth.py", "rotate", expect=("rotated: key …",), absent=(old_key,))
    check("rotation replaced the key", file_key() != old_key and old_key not in STATE["keys"] and file_key() in STATE["keys"])
    revoke_connection()
    run("connection revoked: scripts fail with what the agent does", "models.py", "list", "--type", "video", ok=(1,),
        expect=("revoked", "link_local_scripts", "reconnect"))
    run("re-linking through a revoked connection is refused", "auth.py", "exchange", "--code", mint_link_code(),
        ok=(1,), expect=("was revoked", "reconnect the connector"))
    reconnect()
    run("after reconnecting: one exchange links again", "auth.py", "exchange", "--code", mint_link_code(),
        expect=("linked: key …",))
    run("scripts work again", "models.py", "list", "--type", "video")
    run("logout --revoke", "auth.py", "logout", "--revoke", expect=("revoked: key …", "removed"))
    run("no connector: auth.py login (device flow, one approval)", "auth.py", "login", "--no-browser", "--wait", "30",
        expect=("BCDF-GHJK", "linked: key …"))
    run("signed in through the device flow", "auth.py", "status", expect=("accepted",))
    srv.shutdown()
    master = root / "renders/v01_master.mp4"
    if master.exists():
        info = common.probe(master)
        print(f"\nmaster: {info['width']}x{info['height']} {info['fps']}fps {info['duration']:.2f}s audio={info['has_audio']}")
    failed = [n for ok, n, _ in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} steps passed" + (f"; failed: {', '.join(failed)}" if failed else ""))
    if a.keep or failed:
        print(f"project kept at: {root}")
    else:
        shutil.rmtree(work, ignore_errors=True)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
