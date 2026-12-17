#!/usr/bin/env python3
"""Environment & Tokentide readiness check for Motion Graphics Studio (Python, Node, Chrome, FFmpeg, API key)."""
from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

import apiclient as api
import common
import ffmpeg_setup

CORE_MODELS = (
    ("image", "muse-image-2"),
    ("inpaint", "muse-image-2-edit"),
    ("video", "kling-v4-5-preview-image-to-video"),
    ("video", "kling-v4-5-preview-text-to-video"),
    ("music", "lyria-3-pro"),
    ("music", "elevenlabs-sound-effects-v2"),
)


def _cmd_out(cmd: list[str]) -> str | None:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        if r.returncode == 0:
            return (r.stdout or r.stderr).strip().splitlines()[0]
    except Exception:
        pass
    return None


def find_browser() -> str | None:
    candidates = [
        os.environ.get("REMOTION_CHROME_EXECUTABLE", ""),
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        shutil.which("google-chrome") or "",
        shutil.which("chromium") or "",
        shutil.which("chromium-browser") or "",
    ]
    for c in candidates:
        if c and Path(c).exists():
            return c
    return None


def main():
    p = argparse.ArgumentParser(description="Check Motion Graphics Studio runtime and Tokentide connection")
    p.add_argument("--fix", action="store_true", help="Install plugin-managed FFmpeg if missing")
    p.add_argument("--offline", action="store_true", help="Skip network checks (API/update check)")
    a = p.parse_args()
    ok = True

    print(f"[OK] Python {platform.python_version()}")

    node_v = _cmd_out(["node", "--version"])
    npm_v = _cmd_out(["npm", "--version"])
    if node_v and npm_v:
        major = int(node_v.lstrip("v").split(".")[0])
        if major >= 20:
            print(f"[OK] Node {node_v} · npm {npm_v}")
        else:
            print(f"[WARN] Node {node_v} detected (Node 20+ recommended for Remotion)")
    else:
        print("[FAIL] Node.js / npm missing (install Node 20+ LTS for Remotion rendering)")
        ok = False

    browser = find_browser()
    if browser:
        print(f"[OK] Chrome/Chromium: {browser}")
    else:
        print("[WARN] No system Chrome/Chromium found (Remotion will download headless shell on first render)")

    ff = common.ffmpeg_bin()
    if not ff and a.fix:
        try:
            ffmpeg_setup.install()
            ff = common.ffmpeg_bin()
        except Exception as e:
            print(f"[FAIL] FFmpeg install failed: {e}")
            ok = False
    if ff:
        ver = _cmd_out([ff, "-version"]) or ff
        print(f"[OK] {ver}")
    else:
        print("[FAIL] FFmpeg missing (re-run with --fix)")
        ok = False

    if a.offline:
        sys.exit(0 if ok else 1)

    try:
        installed = common.skill_version()
        latest, err = common.latest_plugin_version()
        if installed and latest and common.version_tuple(latest) > common.version_tuple(installed):
            print(f"[UPDATE] {common.PLUGIN_NAME} {latest} is available (installed: {installed}) — {common.update_instructions()}")
        elif installed:
            note = "up to date" if latest else f"update check skipped: {err}"
            print(f"[OK] plugin {common.PLUGIN_NAME} {installed} (motion-graphics ships inside it) · {note}")
    except Exception:
        pass

    key, src = api.key_source()
    if not key:
        print("[FAIL] No Tokentide API key linked. Call connector tool `link_local_scripts` then run `auth.py exchange --code <code>`.")
        ok = False
    else:
        masked = f"{key[:8]}…{key[-4:]}" if len(key) > 12 else "…"
        print(f"[OK] Tokentide key {masked} ({src})")
        try:
            mkt = api.get("/market", auth=False, retries=1).json()
            std = mkt.get("standard", {})
            lt = mkt.get("lowtide", {})
            print(f"[OK] Market: standard x{std.get('multiplier')} ({std.get('savings_pct')}% off) · lowtide open={lt.get('open')} x{lt.get('multiplier')}")
            acct = api.get("/account", retries=1).json()
            print(f"[OK] Account: tier={acct.get('tier')} · spendable=${acct.get('spendable_usd')} · free_use={acct.get('free_use', False)}")
            by_type: dict[str, set[str]] = {}
            for kind in ("image", "inpaint", "video", "music"):
                data = api.get(f"/models?type={kind}", retries=1).json().get("data", [])
                by_type[kind] = {m.get("id") for m in data}
            missing = [mid for kind, mid in CORE_MODELS if mid not in by_type.get(kind, set())]
            if missing:
                print(f"[WARN] Some Motion Graphics models hidden/unavailable for this key: {', '.join(missing)} (check key privacy mode='all')")
            else:
                print(f"[OK] All {len(CORE_MODELS)} default Motion Graphics models available (Muse Image 2, Kling 4.5 Preview, Lyria 3 Pro, ElevenLabs SFX v2)")
        except Exception as e:
            print(f"[FAIL] Tokentide API check failed: {e}")
            ok = False

    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
