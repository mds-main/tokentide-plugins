#!/usr/bin/env python3
"""Tokentide Cinema Studio — interactive HTML bridge for the professional-video skill (stdlib only).

Launches a Tokentide-branded local web Studio (`templates/studio.html`) bound strictly to 127.0.0.1
that guides the user through initial brief & reference grounding, Essential / Pro / Max tier & SOTA
model selection, live itemized whole-video quotes, real-time production monitoring (SSE live feed +
interactive checkpoints), and a final Cinema Premiere & Asset Vault with native OS folder opening
and clean handoff back to the coding agent UI.

  studio.py start    --project P [--step brief|tier|quote|production|premiere] [--lang auto|en|es] [--no-open]
  studio.py wait     --project P --for selection|checkpoint|close|any [--timeout 1800]
  studio.py update   --project P [--phase N] [--phase-status ...] [--progress 0..100] [--headline ...] [--detail ...]
  studio.py complete --project P [--spec briefs/v01.json] [--summary ...] [--wait-close]
  studio.py status   --project P [--json]
  studio.py export   --project P [--out P/studio_premiere.html]
  studio.py stop     --project P
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import hashlib
import json
import mimetypes
import os
import platform
import queue
import re
import secrets
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import apiclient as api
import common

SCRIPT_PATH = Path(__file__).resolve()
SERVER_VERSION = common.skill_version()  # the plugin version this Studio ships in (shown to the page too)
TEMPLATE_PATH = common.TEMPLATES_DIR / "studio.html"
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
UPLOAD_CATEGORIES = {"people", "product", "brand", "captures", "references", "fonts", "footage", "music", "sfx"}
VALID_STEPS = ("brief", "tier", "quote", "production", "premiere")
SECRET_NAME_PATTERNS = re.compile(
    r"(^\.env|api[_-]?key|(?:^|[._-])secrets?(?:$|[._-])|(?:^|[._-])tokens?(?:$|[._-])|credentials|server\.json$)",
    re.I,
)
_STATE_LOCK = threading.RLock()

DEFAULT_PHASES = [
    {"id": 0, "key": "setup", "title": "Setup, Tiers & Quote", "es": "Configuración, nivel y presupuesto", "status": "active", "progress": 0, "detail": ""},
    {"id": 1, "key": "grounding", "title": "Visual Grounding", "es": "Referencias visuales", "status": "pending", "progress": 0, "detail": ""},
    {"id": 2, "key": "direction", "title": "Creative Direction & Storyboard", "es": "Dirección y guion gráfico", "status": "pending", "progress": 0, "detail": ""},
    {"id": 5, "key": "spec", "title": "Production Blueprint", "es": "Especificación del vídeo", "status": "pending", "progress": 0, "detail": ""},
    {"id": 6, "key": "keyframes", "title": "Keyframes & Visual Lock", "es": "Fotogramas clave", "status": "pending", "progress": 0, "detail": ""},
    {"id": 7, "key": "video", "title": "Video Takes & Motion", "es": "Tomas de vídeo", "status": "pending", "progress": 0, "detail": ""},
    {"id": 8, "key": "audio", "title": "Voice, Score & SFX", "es": "Voz, música y efectos", "status": "pending", "progress": 0, "detail": ""},
    {"id": 9, "key": "assembly", "title": "Captions & Master Edit", "es": "Subtítulos y montaje", "status": "pending", "progress": 0, "detail": ""},
    {"id": 10, "key": "qa", "title": "Final Quality Gate", "es": "Control de calidad", "status": "pending", "progress": 0, "detail": ""},
    {"id": 11, "key": "packaging", "title": "Packaging & Premiere", "es": "Entrega y estreno", "status": "pending", "progress": 0, "detail": ""},
]

FOLDER_GUIDE = [
    ("renders", "Final Videos & Covers", "Vídeos finales y portadas",
     "Broadcast-ready H.264 master MP4s (−14 LUFS loudness), optional no-music cut, cover thumbnails, and render metrics.",
     "Másteres MP4 H.264 listos para publicar (−14 LUFS), versión opcional sin música, portadas y métricas de render."),
    ("post", "Publishing & Delivery Kits", "Kits de publicación",
     "Platform-tailored titles, descriptions, chapters, hashtags, compliance checklists, and posting JSON for every destination.",
     "Títulos, descripciones, capítulos, hashtags, lista de cumplimiento y JSON adaptados a cada plataforma."),
    ("captions", "Subtitles & Timed Captions", "Subtítulos",
     "Uploadable .srt subtitle tracks for YouTube/LinkedIn/accessibility and styled .ass burn-in caption files.",
     "Pistas .srt listas para subir a YouTube/LinkedIn y archivos .ass con estilo para subtítulos incrustados."),
    ("audio", "Voice, Original Score & SFX", "Voz, música y efectos",
     "Narration takes, word-level transcript timings, mastered instrumental score, and calibrated sound-effect stems.",
     "Tomas de locución, marcas de tiempo por palabra, banda sonora instrumental masterizada y efectos calibrados."),
    ("clips", "Raw Video Takes", "Tomas de vídeo",
     "Generated video clips per shot with sidecar provenance metadata so you can re-cut or swap any take later.",
     "Clips generados por plano con metadatos de trazabilidad para remontar o cambiar cualquier toma más adelante."),
    ("keyframes", "Approved Visual Frames", "Fotogramas clave",
     "Reference-locked hero keyframes and variants used to anchor likeness, product fidelity, and style before motion.",
     "Fotogramas iniciales aprobados y variantes usadas para fijar apariencia, producto y estilo antes de animar."),
    ("assets", "Visual Grounding & Sources", "Referencias y capturas",
     "Your uploaded references (people, product, logos, fonts, footage), autonomous live captures, and Style Masters.",
     "Tus referencias subidas (personas, producto, logos, fuentes, clips), capturas en vivo y referencias de estilo."),
    ("qa", "Quality Verification", "Control de calidad",
     "Contact sheets, timestamped frame strips, and safe-zone overlays confirming sharpness and zero cropped text.",
     "Hojas de contacto, tiras de fotogramas y guías de zona segura que verifican nitidez y textos sin recortes."),
    ("strategy", "Treatment & Storyboard", "Guion y estrategia",
     "Creative treatment, shot-by-shot storyboard, visual bible, or growth strategy documents.",
     "Tratamiento creativo, guion gráfico plano a plano, biblia visual o estrategia de crecimiento."),
    ("briefs", "Production Specs", "Especificaciones",
     "Declarative JSON video specs (v01.json, …) — the single source of truth used to re-render or iterate any shot.",
     "Especificaciones JSON declarativas (v01.json, …) que sirven como fuente única para volver a renderizar o iterar."),
    ("logs", "Spend Ledger & Job Queue", "Registro y costes",
     "Exact per-call Tokentide billing ledger (with official API list price comparison & tide savings) and queued job records.",
     "Registro exacto de cada llamada en Tokentide (comparativa oficial y ahorro de marea) y cola de trabajos."),
]


# ---------------------------------------------------------------- state helpers
def studio_dir(root: Path) -> Path:
    d = root / "studio"
    d.mkdir(parents=True, exist_ok=True)
    return d


def state_path(root: Path) -> Path:
    return studio_dir(root) / "state.json"


def server_path(root: Path) -> Path:
    return studio_dir(root) / "server.json"


def events_path(root: Path) -> Path:
    return studio_dir(root) / "events.jsonl"


def append_event(root: Path, kind: str, payload: dict | None = None) -> dict:
    ev = {"ts": common.now_iso(), "event": kind, "data": payload or {}}
    p = events_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(ev, ensure_ascii=False) + "\n")
    return ev


def detect_lang(root: Path, requested: str = "auto") -> str:
    if requested and requested != "auto":
        return requested.lower()[:2]
    meta = common.project_meta(root)
    langs = meta.get("languages") or []
    if langs and str(langs[0]).lower().startswith("es"):
        return "es"
    return "en"


def default_state(root: Path, step: str = "brief", lang: str = "auto") -> dict:
    meta = common.project_meta(root)
    tiers = common.load_json(root / "model_tiers.json", default={}) or {}
    plan = dict(tiers.get("plan") or {
        "videos": 1, "shots": 3, "takes": 2, "clip_seconds": 5, "resolution": meta.get("video_resolution") or "720p",
        "audio_shots": 1, "keyframes": 3, "scenes": 3, "vo_chars": 260,
        "music_seconds": 25, "music_cues": 0, "sfx": 2, "sfx_seconds": 2, "cutouts": 0,
    })
    return {
        "version": 1,
        "session_id": secrets.token_hex(8),
        "created_at": common.now_iso(),
        "updated_at": common.now_iso(),
        "status": "setup" if step in ("brief", "tier", "quote") else ("complete" if step == "premiere" else "generating"),
        "step": step if step in VALID_STEPS else "brief",
        "ui_lang": detect_lang(root, lang),
        "headline": "Configure your studio production",
        "detail": "Review your canvas, tier, live quote, and references — then launch when ready.",
        "summary": "",
        "phases": [dict(p) for p in DEFAULT_PHASES],
        "plan": plan,
        "wizard": {
            "selection_submitted": False,
            "submitted_at": None,
            "selections": None,
            "uploaded_references": [],
        },
        "checkpoint": None,
        "activity": [
            {"ts": common.now_iso(), "kind": "info", "title": "Tokentide Cinema Studio initialized",
             "detail": f"Workspace ready for {meta.get('name') or root.name}"}
        ],
        "folder_opened": False,
        "folder_opened_at": None,
        "ever_connected": False,
        "close_requested": False,
        "close_reason": None,
        "error_detail": None,
        "closed_at": None,
        "premiere_html": None,
    }


def load_json_opt(path: Path):
    """Read JSON if path exists; return None cleanly if missing or unreadable (never dies)."""
    p = Path(path)
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def _atomic_write_json(path: Path, data) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f"{p.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp, p)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def load_state(root: Path, step: str = "brief", lang: str = "auto") -> dict:
    p = state_path(root)
    with _STATE_LOCK:
        st = load_json_opt(p)
        if not (isinstance(st, dict) and st) and p.is_file():
            # Guard against a brief concurrent cross-process rename before resetting state.
            for _ in range(2):
                time.sleep(0.02)
                st = load_json_opt(p)
                if isinstance(st, dict) and st:
                    return st
        if isinstance(st, dict) and st:
            return st
        st = default_state(root, step=step, lang=lang)
        _atomic_write_json(p, st)
        return st


def save_state(root: Path, st: dict) -> dict:
    with _STATE_LOCK:
        st["updated_at"] = common.now_iso()
        _atomic_write_json(state_path(root), st)
        return st


def push_activity(st: dict, title: str, detail: str = "", kind: str = "info") -> None:
    items = st.setdefault("activity", [])
    items.append({"ts": common.now_iso(), "kind": kind, "title": title, "detail": detail})
    if len(items) > 80:
        del items[:-80]


def format_bytes(n: int) -> str:
    val = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if val < 1024 or unit == "GB":
            return f"{int(val)} B" if unit == "B" else f"{val:.1f} {unit}"
        val /= 1024.0
    return f"{n} B"


def safe_resolve_inside(root: Path, rel: str | None) -> Path | None:
    """Resolve rel strictly inside root; return None on any traversal or secret-file match."""
    base = root.resolve()
    if not rel:
        return base
    clean = str(rel).replace("\\", "/").lstrip("/")
    if not clean or ".." in Path(clean).parts:
        return None
    target = (base / clean).resolve()
    try:
        target.relative_to(base)
    except ValueError:
        return None
    for part in target.relative_to(base).parts:
        if part.startswith(".") or SECRET_NAME_PATTERNS.search(part):
            return None
    return target


# ---------------------------------------------------------------- live project scanners
def scan_market(root: Path) -> dict:
    """Extract live Tokentide tide multiplier & UTC epoch progress from cached models.json (no extra API calls)."""
    now = dt.datetime.now(dt.timezone.utc)
    tau = round(((now.hour * 3600 + now.minute * 60 + now.second) / 86400.0), 4)
    out = {
        "utc_time": now.strftime("%H:%M UTC"),
        "tau": tau,
        "epoch": now.date().isoformat(),
        "standard_multiplier": None,
        "lowtide_multiplier": None,
        "lowtide_open": True,
        "savings_pct": None,
        "lowtide_savings_pct": None,
    }
    models = common.load_models(root)
    for m in models.values():
        tt = m.get("tokentide") if isinstance(m.get("tokentide"), dict) else {}
        std = tt.get("standard") if isinstance(tt.get("standard"), dict) else {}
        lt = tt.get("lowtide") if isinstance(tt.get("lowtide"), dict) else {}
        sm = std.get("multiplier")
        lm = lt.get("multiplier")
        if sm is not None:
            try:
                sf = float(sm)
                out["standard_multiplier"] = round(sf, 4)
                out["savings_pct"] = max(0, round((1.0 - sf) * 100))
            except (TypeError, ValueError):
                pass
        if lm is not None:
            try:
                lf = float(lm)
                out["lowtide_multiplier"] = round(lf, 4)
                out["lowtide_savings_pct"] = max(0, round((1.0 - lf) * 100))
                out["lowtide_open"] = lt.get("open", True) is not False
            except (TypeError, ValueError):
                pass
        if tt.get("epoch"):
            out["epoch"] = str(tt["epoch"])
        if out["standard_multiplier"] is not None:
            break
    return out


def scan_spend(root: Path) -> dict:
    entries = common.ledger_entries(root)
    spent = round(sum(float(e.get("usd") or 0) for e in entries), 4)
    listed = round(sum(float(e.get("list_usd") or 0) for e in entries), 4)
    charged_with_list = round(sum(float(e.get("usd") or 0) for e in entries if e.get("list_usd") is not None), 4)
    saved = round(max(0.0, listed - charged_with_list), 4) if listed else 0.0
    by_kind: dict[str, float] = {}
    counts: dict[str, int] = {}
    for e in entries:
        k = str(e.get("kind") or "other")
        by_kind[k] = round(by_kind.get(k, 0.0) + float(e.get("usd") or 0), 4)
        counts[k] = counts.get(k, 0) + 1
    meta = common.project_meta(root)
    cap = meta.get("budget_usd")
    return {
        "spent_usd": round(spent, 2),
        "spent_exact": spent,
        "list_usd": round(listed, 2),
        "saved_usd": round(saved, 2),
        "saved_pct": round((saved / listed) * 100) if listed > 0 else 0,
        "budget_usd": cap,
        "remaining_usd": round(float(cap) - spent, 2) if cap is not None else None,
        "by_kind": by_kind,
        "counts": counts,
        "calls": len(entries),
        "recent": entries[-12:],
    }


def scan_specs(root: Path) -> list[dict]:
    briefs_dir = root / "briefs"
    if not briefs_dir.is_dir():
        return []
    specs = []
    for p in sorted(briefs_dir.glob("*.json")):
        if p.name.startswith("_"):
            continue
        data = load_json_opt(p)
        if not isinstance(data, dict):
            continue
        vid = str(data.get("id") or p.stem)
        shots = []
        for s in data.get("shots") or []:
            kf = s.get("keyframe") or {}
            v = s.get("video") or {}
            ed = s.get("edit") or {}
            modality = "clip" if s.get("clip") else ("still" if (s.get("image") or (not v and kf.get("mode") in ("file", "frame"))) else "generative")
            shots.append({
                "id": s.get("id"),
                "purpose": s.get("purpose") or "",
                "modality": modality,
                "image": s.get("image"),
                "clip": s.get("clip"),
                "keyframe_selected": kf.get("selected"),
                "keyframe_candidates": kf.get("candidates") or [],
                "keyframe_prompt": (kf.get("prompt") or "")[:220],
                "video_model": v.get("model"),
                "video_selected": v.get("selected"),
                "video_candidates": v.get("candidates") or [],
                "video_duration": v.get("duration") or ed.get("duration"),
                "video_resolution": v.get("resolution"),
                "video_prompt": (v.get("prompt") or "")[:220],
                "edit": ed,
            })
        render_info = load_json_opt(root / "renders" / f"{vid}_render.json")
        posting_info = load_json_opt(root / "post" / f"{vid}_posting.json")
        specs.append({
            "id": vid,
            "file": f"briefs/{p.name}",
            "title": data.get("title") or vid,
            "status": data.get("status") or "draft",
            "canvas": data.get("canvas") or data.get("aspect_ratio") or "16:9",
            "target_duration_s": data.get("target_duration_s"),
            "platforms": data.get("platforms") or [],
            "shots": shots,
            "voiceover": data.get("voiceover") or {},
            "music": data.get("music") or {},
            "sfx": data.get("sfx") or [],
            "captions": data.get("captions") or {},
            "disclosure": data.get("disclosure") or {},
            "render": render_info,
            "posting": posting_info,
        })
    return specs


def scan_jobs(root: Path) -> list[dict]:
    logs_dir = root / "logs"
    if not logs_dir.is_dir():
        return []
    jobs = []
    for p in sorted(logs_dir.glob("*_jobs.json")):
        data = load_json_opt(p)
        if not isinstance(data, dict):
            continue
        items = data.get("jobs") or data.get("takes") or []
        if isinstance(items, dict):
            items = list(items.values())
        for item in items:
            if not isinstance(item, dict):
                continue
            jobs.append({
                "source": p.name,
                "id": item.get("queue_id") or item.get("id") or item.get("name") or "",
                "shot": item.get("shot") or item.get("shot_id") or "",
                "take": item.get("take"),
                "kind": item.get("kind") or ("video" if "video" in p.name else "audio"),
                "model": item.get("model") or "",
                "status": item.get("status") or "planned",
                "output": item.get("output") or item.get("file") or "",
                "quote_usd": item.get("quote_usd") or item.get("usd"),
                "updated": item.get("updated") or item.get("submitted_at") or "",
            })
    return jobs


def _describe_asset(rel: str, name: str, suffix: str) -> tuple[str, str, str, str, bool]:
    """Return (category, title, description, badge, is_primary) for any project file."""
    low = rel.lower()
    stem = Path(name).stem
    parts = Path(rel).parts
    top = parts[0] if parts else ""

    if top == "renders":
        if name.endswith("_master.mp4"):
            vid = name[:-11]
            return ("deliverables", f"Master Video ({vid})",
                    "Your final broadcast-ready H.264 MP4 video (30 fps, −14 LUFS loudness normalized) ready to watch, share, or upload.",
                    "PRIMARY MASTER", True)
        if name.endswith("_nomusic.mp4"):
            vid = name[:-12]
            return ("deliverables", f"No-Music Alternate ({vid})",
                    "Identical master edit without the background score — ideal if you want to attach trending in-app audio on TikTok or Reels.",
                    "ALT MASTER", False)
        if name.endswith("_draft.mp4"):
            return ("deliverables", f"Pacing Draft ({stem})",
                    "Fast-encoded draft preview cut created to review pacing and timing before the final high-quality master encode.",
                    "DRAFT CUT", False)
        if name.endswith("_cover_grid.jpg") or name.endswith("_cover_grid.png"):
            return ("deliverables", f"3:4 Profile Grid Cover ({stem})",
                    "Center-cropped 3:4 poster frame checked for Instagram Reels and TikTok profile grid alignment.",
                    "GRID COVER", False)
        if "_cover" in name and suffix in (".jpg", ".jpeg", ".png", ".webp"):
            return ("deliverables", f"Cover / Thumbnail ({stem})",
                    "High-resolution hero cover frame / thumbnail ready for YouTube Studio, Reels cover upload, or web poster.",
                    "THUMBNAIL", True)
        if name.endswith("_render.json"):
            return ("qa", f"Render Telemetry ({stem})",
                    "Exact render report: timeline cut points, canvas dimensions, duration, LUFS loudness, true peak, and normalization log.",
                    "TELEMETRY", False)

    if top == "post":
        if suffix == ".md":
            plat = stem.split("_", 1)[-1].replace("-", " ").title() if "_" in stem else stem.title()
            return ("publishing", f"{plat} Publishing Kit",
                    f"Ready-to-paste title, copy, chapters, hashtags, AI disclosure checklist, and upload instructions tailored for {plat}.",
                    "UPLOAD KIT", True)
        if name.endswith("_posting.json"):
            return ("publishing", f"Structured Posting Bundle ({stem})",
                    "Machine-readable summary of every destination's copy, hashtags, master video file, and lint status.",
                    "MANIFEST", False)

    if top == "captions":
        if suffix == ".srt":
            return ("publishing", f"SRT Subtitles ({stem})",
                    "Standard timed subtitle file — upload directly to YouTube, LinkedIn, X, or video players for accessibility, SEO, and auto-translations.",
                    "SUBTITLES", True)
        if suffix == ".ass":
            return ("publishing", f"Styled Burn-In Captions ({stem})",
                    "Advanced SubStation Alpha caption stylesheet used by FFmpeg to render animated word-highlighted captions onto the master video.",
                    "STYLED ASS", False)

    if top == "audio":
        if "vo" in stem.lower() or "voice" in stem.lower() or "tts" in stem.lower():
            if suffix == ".json":
                return ("audio", f"Word Timings Transcript ({stem})",
                        "Word-level timestamp map generated by ASR so captions and visual cuts lock tightly to spoken cadence.",
                        "TIMINGS", False)
            return ("audio", f"Voice-Over Stem ({stem})",
                    "Clean narration audio track ready for mastering, re-timing, or multilingual dubbing.",
                    "VOICE STEM", False)
        if "score" in stem.lower() or "music" in stem.lower():
            return ("audio", f"Original Musical Score ({stem})",
                    "Custom-composed, rights-safe instrumental score (with Vocal-Pocket EQ & crossfade shaping when mastered).",
                    "SCORE STEM", False)
        if "sfx" in stem.lower():
            return ("audio", f"Sound Effect ({stem})",
                    "Calibrated foley, ambient bed, or editorial transition accent aligned to visual beats.",
                    "SFX STEM", False)
        return ("audio", f"Audio Asset ({stem})",
                "Generated or processed audio stem used in the final −14 LUFS sound mix.",
                "AUDIO", False)

    if top == "clips":
        return ("visuals", f"Video Take ({stem})",
                "Individual generated video clip take before trimming, Ken Burns, transitions, and final master assembly.",
                "VIDEO TAKE", False)

    if top == "keyframes":
        return ("visuals", f"Keyframe Visual ({stem})",
                "High-resolution still keyframe locking character/product likeness and art direction before animating motion.",
                "KEYFRAME", False)

    if top == "qa":
        if "safezone" in low or "safe" in low:
            return ("qa", f"Safe-Zone Verification ({stem})",
                    "Overlay check verifying faces, titles, and captions stay clear of platform UI buttons and playback scrub bars.",
                    "SAFE ZONE", False)
        if "sheet" in low or "contact" in low or "frames" in low:
            return ("qa", f"Visual QA Contact Sheet ({stem})",
                    "Frame-by-frame inspection sheet confirming opening hook strength, visual continuity, and zero warped text.",
                    "QA FRAMES", False)
        return ("qa", f"Quality Check ({stem})",
                "Automated or visual quality-assurance artifact produced during Phase 10 verification.",
                "QA", False)

    if top == "assets":
        sub = parts[1] if len(parts) > 2 else "references"
        sub_map = {
            "people": ("People / Talent Reference", "Real person photo used to preserve facial identity and continuity across generated shots."),
            "product": ("Product Reference", "Real product photo or clean cutout used to preserve exact geometry, colors, and branding."),
            "captures": ("Live App / Screen Capture", "Razor-sharp real UI screenshot animated with zero-distortion focal Ken Burns motion ($0 generation cost)."),
            "brand": ("Brand Asset", "Logo or brand mark used for overlays, end cards, and visual consistency."),
            "fonts": ("Custom Typography", "Licensed font file applied to captions and title overlays."),
            "references": ("Style / Visual Reference", "Locked visual reference or Style Master guiding lighting, palette, and art direction."),
            "footage": ("Real Video Footage", "Authentic live-action or screen-recorded video clip integrated into the edit."),
            "scenes": ("Scene Background", "Generated or captured environment plate used as the backdrop for multi-edit compositing."),
            "music": ("Source Music", "Reference or licensed music file stored in the project."),
            "sfx": ("Source SFX", "Custom sound effect stored in the project."),
        }
        t_lbl, desc = sub_map.get(sub, ("Project Asset", "Source visual or audio reference stored in assets/."))
        return ("grounding", f"{t_lbl} · {name}", desc, sub.upper(), False)

    if top in ("strategy", "research"):
        return ("planning", f"{stem.replace('-', ' ').replace('_', ' ').title()}",
                "Pre-production creative treatment, storyboard, or audience/virality research document guiding the video.",
                top.upper(), False)

    if top == "briefs":
        return ("planning", f"Video Production Spec ({stem})",
                "Complete JSON blueprint (shots, prompts, timings, audio mix, captions, and packaging) so you can re-render or iterate anytime.",
                "SPEC JSON", False)

    if top == "logs":
        if name == "ledger.jsonl":
            return ("qa", "Tokentide Spend & Savings Ledger",
                    "Exact line-by-line record of every API call, Tokentide charge, official API list price, and tide discount saved.",
                    "BILLING", False)
        if "jobs" in name:
            return ("qa", f"Media Job Queue Log ({stem})",
                    "Queue IDs, polling timestamps, and completion states for queued video and audio generation jobs.",
                    "JOB LOG", False)
        return ("qa", f"Production Log ({name})", "Operational tracking log for performance or generation telemetry.", "LOG", False)

    if name == "model_tiers.md":
        return ("planning", "Live Model Tiers Report",
                "Snapshot of Essential, Pro, and Max models rated by Arena leaderboard with live Tokentide quotes.",
                "MODELS", False)
    if name == "cost_quote.json":
        return ("planning", "Approved Up-Front Quote",
                "Itemized whole-video cost quote approved before paid generation began.",
                "QUOTE", False)
    if name == "project.json":
        return ("planning", "Project Configuration",
                "Core project metadata: canvas aspect ratio, platforms, budget cap, and selected @model aliases.",
                "CONFIG", False)

    return ("planning", name, "Project artifact produced in your Tokentide workspace.", "FILE", False)


def _media_type(suffix: str) -> str:
    if suffix in (".mp4", ".mov", ".webm", ".m4v"):
        return "video"
    if suffix in (".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"):
        return "image"
    if suffix in (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"):
        return "audio"
    if suffix in (".md", ".markdown"):
        return "markdown"
    if suffix in (".json", ".jsonl"):
        return "json"
    if suffix in (".srt", ".ass", ".txt", ".csv", ".yaml", ".yml"):
        return "text"
    return "other"


def scan_assets(root: Path) -> tuple[list[dict], list[dict]]:
    """Walk project folder and build rich categorized asset catalog + folder guide."""
    base = root.resolve()
    assets = []
    folder_counts: dict[str, int] = {}
    folder_sizes: dict[str, int] = {}

    # Detect media sidecar JSONs so we don't clutter the user's asset explorer with raw .png.json sidecars
    media_stems = set()
    all_files = []
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and d not in ("studio", "__pycache__"))
        for fn in sorted(filenames):
            if fn.startswith(".") or SECRET_NAME_PATTERNS.search(fn):
                continue
            if fn in ("models.json", "arena.json", "model_tiers.json", "model_options.json", "model_match.json",
                      "studio_premiere.html", "_example_spec.json"):
                continue
            fp = Path(dirpath) / fn
            rel = fp.relative_to(base).as_posix()
            if fp.suffix.lower() in (".mp4", ".png", ".jpg", ".jpeg", ".webp", ".mp3", ".wav", ".m4a"):
                media_stems.add(rel.rsplit(".", 1)[0])
            all_files.append((fp, rel))

    for fp, rel in all_files:
        suffix = fp.suffix.lower()
        if suffix == ".json":
            stem_key = rel[:-5]
            if stem_key in media_stems:
                continue  # provenance sidecar of a media file
        try:
            st = fp.stat()
        except OSError:
            continue
        top = Path(rel).parts[0] if "/" in rel else "."
        folder_counts[top] = folder_counts.get(top, 0) + 1
        folder_sizes[top] = folder_sizes.get(top, 0) + st.st_size
        cat, title, desc, badge, is_primary = _describe_asset(rel, fp.name, suffix)
        assets.append({
            "rel_path": rel,
            "name": fp.name,
            "folder": top,
            "category": cat,
            "title": title,
            "description": desc,
            "badge": badge,
            "is_primary": is_primary,
            "media_type": _media_type(suffix),
            "size_bytes": st.st_size,
            "size_human": format_bytes(st.st_size),
            "mtime": int(st.st_mtime),
        })

    cat_order = {"deliverables": 0, "publishing": 1, "audio": 2, "visuals": 3, "grounding": 4, "qa": 5, "planning": 6}
    assets.sort(key=lambda a: (0 if a["is_primary"] else 1, cat_order.get(a["category"], 9), a["rel_path"]))

    folders = []
    for key, title, title_es, desc, desc_es in FOLDER_GUIDE:
        folders.append({
            "name": key,
            "title": title,
            "title_es": title_es,
            "description": desc,
            "description_es": desc_es,
            "count": folder_counts.get(key, 0),
            "size_human": format_bytes(folder_sizes.get(key, 0)),
            "exists": (base / key).is_dir(),
        })
    return assets, folders


def infer_auto_phases(st: dict, specs: list[dict], jobs: list[dict], assets: list[dict], meta: dict) -> list[dict]:
    """Keep phase statuses accurate by combining explicit agent updates with observable files on disk."""
    phases = [dict(p) for p in (st.get("phases") or DEFAULT_PHASES)]
    by_id = {p["id"]: p for p in phases}
    cats = {a["category"] for a in assets}
    folders = {a["folder"] for a in assets}

    def mark_if_pending(pid: int, new_status: str, detail: str = ""):
        p = by_id.get(pid)
        if p and p["status"] == "pending":
            p["status"] = new_status
            if new_status == "done":
                p["progress"] = 100
            if detail and not p.get("detail"):
                p["detail"] = detail

    if st.get("wizard", {}).get("selection_submitted") or meta.get("models"):
        mark_if_pending(0, "done", f"Tier: {meta.get('models_tier') or 'custom'}")
    if "grounding" in cats or "assets" in folders:
        mark_if_pending(1, "done" if specs else "active")
    if "strategy" in folders or "research" in folders:
        mark_if_pending(2, "done" if specs else "active")
    if specs:
        mark_if_pending(5, "done", f"{len(specs)} spec(s)")
    if "keyframes" in folders:
        mark_if_pending(6, "done" if ("clips" in folders or "renders" in folders) else "active")
    if jobs or "clips" in folders:
        any_pending = any(j.get("status") in ("queued", "processing", "planned", "submitting") for j in jobs if j.get("kind") == "video")
        mark_if_pending(7, "active" if any_pending else "done")
    if "audio" in folders:
        mark_if_pending(8, "done" if "renders" in folders else "active")
    if "renders" in folders or "captions" in folders:
        has_master = any(a["rel_path"].endswith("_master.mp4") for a in assets)
        mark_if_pending(9, "done" if has_master else "active")
    if "qa" in folders:
        mark_if_pending(10, "done" if "post" in folders else "active")
    if "post" in folders or st.get("step") == "premiere":
        mark_if_pending(11, "done" if st.get("step") == "premiere" else "active")

    # Promote any earlier phase left in "active" once a later phase is already "done" (unless waiting for input/error)
    done_ids = [p["id"] for p in phases if p["status"] == "done"]
    max_done = max(done_ids) if done_ids else -1
    for p in phases:
        if p["id"] < max_done and p["status"] in ("pending", "active"):
            p["status"] = "done"
            p["progress"] = 100
    return phases


def build_snapshot(root: Path, *, live: bool = True) -> dict:
    """Assemble the complete live state payload sent to the Studio HTML artifact."""
    st = load_state(root)
    meta = common.project_meta(root)
    tiers = load_json_opt(root / "model_tiers.json")
    quote = load_json_opt(root / "cost_quote.json")
    specs = scan_specs(root)
    jobs = scan_jobs(root)
    spend = scan_spend(root)
    assets, folders = scan_assets(root)
    market = scan_market(root)
    phases = infer_auto_phases(st, specs, jobs, assets, meta)

    # Privacy mode check from cached models
    models_map = common.load_models(root)
    priv_vals = {(m.get("model_spec") or {}).get("privacy") or (m.get("tokentide") or {}).get("privacy_tier")
                 for m in models_map.values()}
    private_only = bool(models_map) and ("anonymized" not in priv_vals)

    # Master deliverables summary for Premiere hero (prefer st["primary_vid"] if specified)
    pvid = st.get("primary_vid")
    def _prefer(items):
        if not items:
            return None
        if pvid:
            hit = next((x for x in items if Path(x["name"]).stem.startswith(pvid + "_")), None)
            if hit:
                return hit
        return items[-1]

    masters = [a for a in assets if a["rel_path"].endswith("_master.mp4")]
    nomusics = [a for a in assets if a["rel_path"].endswith("_nomusic.mp4")]
    covers = [a for a in assets if a["folder"] == "renders" and "_cover" in a["name"] and not a["name"].endswith("_grid.jpg") and a["media_type"] == "image"]
    grid_covers = [a for a in assets if a["folder"] == "renders" and "_cover_grid" in a["name"]]
    srts = [a for a in assets if a["folder"] == "captions" and a["name"].endswith(".srt")]
    qa_sheets = [a for a in assets if a["folder"] == "qa" and a["media_type"] == "image"]
    latest_spec = (next((s for s in specs if s.get("id") == pvid), None) if pvid else None) or (specs[-1] if specs else None)

    return {
        "live": live,
        "agent_app": api.app_name(),
        "studio_version": SERVER_VERSION,
        "server_time": common.now_iso(),
        "project_dir": str(root.resolve()),
        "session_id": st.get("session_id"),
        "status": st.get("status", "setup"),
        "step": st.get("step", "brief"),
        "ui_lang": st.get("ui_lang", "en"),
        "headline": st.get("headline", ""),
        "detail": st.get("detail", ""),
        "summary": st.get("summary", ""),
        "project": meta,
        "market": market,
        "private_only": private_only,
        "tiers": tiers,
        "quote": quote,
        "plan": st.get("plan") or (tiers.get("plan") if isinstance(tiers, dict) else {}),
        "wizard": st.get("wizard") or {},
        "phases": phases,
        "checkpoint": st.get("checkpoint"),
        "activity": st.get("activity") or [],
        "specs": specs,
        "latest_spec": latest_spec,
        "jobs": jobs,
        "spend": spend,
        "assets": assets,
        "folders": folders,
        "premiere": {
            "master": _prefer(masters),
            "nomusic": _prefer(nomusics),
            "cover": _prefer(covers),
            "grid_cover": _prefer(grid_covers),
            "srt": _prefer(srts),
            "qa_sheets": qa_sheets,
            "render": latest_spec.get("render") if latest_spec else None,
            "posting": latest_spec.get("posting") if latest_spec else None,
        },
        "folder_opened": bool(st.get("folder_opened")),
        "ever_connected": bool(st.get("ever_connected")),
        "close_requested": bool(st.get("close_requested")),
        "close_reason": st.get("close_reason"),
        "closed_at": st.get("closed_at"),
    }


# ---------------------------------------------------------------- repricing engine
def reprice_plan(root: Path, payload: dict) -> dict:
    """Calculate an itemized Tokentide quote using cached model_tiers.json prices (fast & consistent)
    with live models.py Pricer lookup when force_live=True or when a model/resolution is uncached."""
    import models as M

    meta = common.project_meta(root)
    tiers_doc = load_json_opt(root / "model_tiers.json") or {}
    models_map = common.load_models(root)
    tier = str(payload.get("tier") or meta.get("models_tier") or "pro").lower()
    if tier == "default":
        tier = "pro"
    lane = str(payload.get("lane") or "standard").lower()
    if lane not in ("standard", "lowtide"):
        lane = "standard"
    force_live = bool(payload.get("force_live"))

    # Build model picks from selected tier + explicit overrides
    tier_block = ((tiers_doc.get("tiers") or {}).get(tier) or tiers_doc.get("default") or {})
    picks = dict(tier_block.get("models") or meta.get("models") or {})
    overrides = payload.get("models") or {}
    for k, v in overrides.items():
        if v:
            picks[k] = str(v)

    if "i2v" in overrides and "i2v_audio" not in overrides and overrides.get("i2v") in models_map:
        m = models_map[overrides["i2v"]]
        if M.bool_caps(m, "audio") or M.family_version(m["id"])[0] in M.NATIVE_AUDIO_FAMILIES:
            picks["i2v_audio"] = overrides["i2v"]

    if "bg_remove" not in picks and models_map:
        bg = M.bg_remove_model(models_map)
        if bg:
            picks["bg_remove"] = bg

    raw_plan = payload.get("plan") or {}
    base_plan = dict(tiers_doc.get("plan") or M.PLAN)
    plan = {}
    for k, default_v in M.PLAN.items():
        v = raw_plan.get(k, base_plan.get(k, default_v))
        if k == "resolution":
            plan[k] = str(payload.get("resolution") or raw_plan.get("resolution")
                          or tier_block.get("video_resolution") or M.TIER_RESOLUTION.get(tier, "720p"))
        else:
            try:
                plan[k] = max(0, int(v))
            except (TypeError, ValueError):
                plan[k] = default_v
    plan["videos"] = max(1, plan.get("videos", 1))
    plan["audio_shots"] = min(plan.get("audio_shots", 0), plan.get("shots", 0))

    # Build cached unit-price index from model_tiers.json so tier switches & slider tweaks
    # are instantaneous, rate-limit friendly, and 100% consistent with Act 02 tier cards!
    cached_video: dict[tuple[str, str, bool], tuple[float, float | None, int]] = {}
    cached_audio: dict[tuple[str, str], tuple[float, float | None, int]] = {}
    cached_tts: dict[str, tuple[float, float | None, int]] = {}
    base_clip_s = max(1, int(base_plan.get("clip_seconds") or 5))
    base_mus_s = max(1, int(base_plan.get("music_seconds") or 20))
    base_sfx_s = max(1, int(base_plan.get("sfx_seconds") or 2))
    base_vo_c = max(1, int(base_plan.get("vo_chars") or 260))

    for t_entry in (tiers_doc.get("tiers") or {}).values():
        t_res = str(t_entry.get("video_resolution") or "720p").lower()
        for ln in (t_entry.get("lines") or []):
            mid, u, lst = ln.get("model"), ln.get("unit_usd"), ln.get("list_usd")
            if not mid or u is None:
                continue
            j = ln.get("job")
            if j in ("i2v", "i2v_audio"):
                cached_video[(mid, t_res, j == "i2v_audio")] = (float(u), float(lst) if lst is not None else None, base_clip_s)
            elif j == "music":
                cached_audio[(mid, "music")] = (float(u), float(lst) if lst is not None else None, base_mus_s)
            elif j == "sfx":
                cached_audio[(mid, "sfx")] = (float(u), float(lst) if lst is not None else None, base_sfx_s)
            elif j == "tts":
                cached_tts[mid] = (float(u), float(lst) if lst is not None else None, base_vo_c)
    for opt in (tiers_doc.get("max_sota_video") or []):
        if opt.get("id") and opt.get("clip_usd") is not None:
            cached_video.setdefault((opt["id"], "1080p", False), (float(opt["clip_usd"]), None, 5))
            cached_video.setdefault((opt["id"], "1080p", True), (round(float(opt["clip_usd"]) * 1.25, 4), None, 5))
    for opt in (tiers_doc.get("max_sota_music") or []):
        if opt.get("id") and opt.get("price_usd") is not None:
            cached_audio.setdefault((opt["id"], "music"), (float(opt["price_usd"]), None, base_mus_s))
    for opt in (tiers_doc.get("max_sota_sfx") or []):
        if opt.get("id") and opt.get("price_usd") is not None:
            cached_audio.setdefault((opt["id"], "sfx"), (float(opt["price_usd"]), None, base_sfx_s))

    fb = M.fallback_prices(root)
    for (mid, _, _), (u, _, sec) in cached_video.items():
        fb.setdefault(mid, u / max(1, sec))
    for (mid, kind), (u, _, sec) in cached_audio.items():
        fb.setdefault(mid, u / max(1, sec))

    M.LANE = lane
    api.set_lane(lane)
    api.use_project(root)

    class StudioPricer(M.Pricer):
        def _apply_lane(self, mid: str, std_usd: float, lst_usd: float | None) -> tuple[float, float | None]:
            if lane != "lowtide":
                return std_usd, lst_usd
            m = self.models.get(mid) or {}
            lt_mult = M.tt_multiplier(m, "lowtide")
            std_mult = M.tt_multiplier(m, "standard")
            if lst_usd is not None and lt_mult:
                return round(lst_usd * lt_mult, 6), lst_usd
            if lt_mult and std_mult and std_mult > 0:
                return round(std_usd * (lt_mult / std_mult), 6), lst_usd
            return std_usd, lst_usd

        def video(self, mid, seconds, res, audio):
            if not force_live:
                hit = cached_video.get((mid, str(res).lower(), bool(audio)))
                if hit:
                    u, lst, ref_s = hit
                    scale = float(seconds) / max(1.0, float(ref_s))
                    s_u, s_lst = round(u * scale, 6), (round(lst * scale, 6) if lst is not None else None)
                    adj_u, adj_lst = self._apply_lane(mid, s_u, s_lst)
                    return adj_u, adj_lst, "quote", f"{seconds}s {res}{' with sound' if audio else ''}"
            return super().video(mid, seconds, res, audio)

        def audio(self, mid, seconds=None, chars=None):
            if not force_live:
                if chars and mid in cached_tts:
                    u, lst, ref_c = cached_tts[mid]
                    scale = float(chars) / max(1.0, float(ref_c))
                    s_u, s_lst = round(u * scale, 6), (round(lst * scale, 6) if lst is not None else None)
                    adj_u, adj_lst = self._apply_lane(mid, s_u, s_lst)
                    return adj_u, adj_lst, "quote", ""
                for kind in ("music", "sfx"):
                    if (mid, kind) in cached_audio:
                        u, lst, ref_s = cached_audio[(mid, kind)]
                        m_entry = self.models.get(mid)
                        flat_track = (kind == "music") and (common.audio_duration_for(m_entry, seconds or ref_s) is None)
                        scale = 1.0 if flat_track else (float(seconds or ref_s) / max(1.0, float(ref_s)))
                        s_u, s_lst = round(u * scale, 6), (round(lst * scale, 6) if lst is not None else None)
                        adj_u, adj_lst = self._apply_lane(mid, s_u, s_lst)
                        return adj_u, adj_lst, "quote", ""
            return super().audio(mid, seconds=seconds, chars=chars)

    pricer = StudioPricer(models_map, lane, fb)
    rows = M.plan_lines(picks, plan, pricer)
    # Attach human-readable display names on every line
    for r in rows:
        mid = r.get("model")
        r["model_name"] = M.display_name(models_map[mid]) if mid in models_map else (mid or "—")

    summary = M.summarize(rows, plan, models_map, lane)
    list_total = round(sum(float(r.get("list_total") or 0) for r in rows if r.get("list_total") is not None), 2)
    saved_usd = round(max(0.0, list_total - float(summary.get("total_usd") or 0)), 2) if list_total else 0.0
    saved_pct = round((saved_usd / list_total) * 100) if list_total > 0 else 0
    cap = payload.get("budget_usd", meta.get("budget_usd"))
    spent = common.spent_usd(root)

    return {
        "generated": common.now_iso(),
        "lane": lane,
        "tier": tier,
        "plan": plan,
        "models": picks,
        "names": {k: (M.display_name(models_map[v]) if v in models_map else v) for k, v in picks.items() if v},
        "lines": rows,
        "list_total_usd": list_total,
        "saved_usd": saved_usd,
        "saved_pct": saved_pct,
        "budget_usd": cap,
        "spent_usd": round(spent, 2),
        **summary,
    }


# ---------------------------------------------------------------- OS folder opener & static export
def open_os_path(target: Path, reveal: bool = False) -> tuple[bool, str]:
    """Open a folder (or reveal a file) in the native OS file manager safely."""
    sys_name = platform.system()
    try:
        if sys_name == "Darwin":
            cmd = ["open", "-R", str(target)] if (reveal and target.is_file()) else ["open", str(target)]
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True, "Opened in Finder"
        if sys_name == "Windows":
            if reveal and target.is_file():
                subprocess.Popen(["explorer", "/select,", str(target)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                os.startfile(str(target))  # type: ignore[attr-defined]
            return True, "Opened in File Explorer"
        folder = target.parent if target.is_file() else target
        subprocess.Popen(["xdg-open", str(folder)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True, "Opened in file manager"
    except Exception as exc:
        return False, str(exc)


def render_html(root: Path, *, token: str = "", live: bool = True, snapshot: dict | None = None) -> str:
    if not TEMPLATE_PATH.is_file():
        common.die(f"Studio HTML template missing: {TEMPLATE_PATH}")
    tpl = TEMPLATE_PATH.read_text(encoding="utf-8")
    snap = snapshot if snapshot is not None else build_snapshot(root, live=live)
    boot = {"live": live, "token": token, "initialState": snap}
    # Escape </script> defensively when embedding JSON into HTML
    boot_json = json.dumps(boot, ensure_ascii=False).replace("</", "<\\/")
    return tpl.replace("/*__TOKENTIDE_BOOT_JSON__*/null", boot_json, 1)


def export_static_html(root: Path, out_path: Path | None = None) -> Path:
    snap = build_snapshot(root, live=False)
    html = render_html(root, token="", live=False, snapshot=snap)
    dst = out_path or (root / "studio_premiere.html")
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(html, encoding="utf-8")
    return dst


# ---------------------------------------------------------------- Live HTTP + SSE daemon
class StudioRuntime:
    def __init__(self, root: Path, token: str):
        self.root = root.resolve()
        self.token = token
        self.lock = threading.Lock()
        self.clients: set[queue.Queue] = set()
        self.last_sig = ""
        self.stop_event = threading.Event()
        self.server: ThreadingHTTPServer | None = None
        self.beacon_timer: threading.Timer | None = None

    def register(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=16)
        with self.lock:
            self.clients.add(q)
            if self.beacon_timer:
                self.beacon_timer.cancel()
                self.beacon_timer = None
        st = load_state(self.root)
        if not st.get("ever_connected"):
            st["ever_connected"] = True
            save_state(self.root, st)
        return q

    def unregister(self, q: queue.Queue) -> None:
        with self.lock:
            self.clients.discard(q)
            remaining = len(self.clients)
        if remaining == 0:
            # If the last browser tab disconnected (even without sendBeacon), start the reload-safe handoff timer.
            self.schedule_beacon_close(6.0, source="tab_disconnected")

    def broadcast(self, event: str = "state", payload: dict | None = None) -> None:
        data = payload if payload is not None else build_snapshot(self.root, live=True)
        msg = f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode("utf-8")
        with self.lock:
            dead = []
            for q in list(self.clients):
                try:
                    q.put_nowait(msg)
                except queue.Full:
                    try:
                        q.get_nowait()
                        q.put_nowait(msg)
                    except Exception:
                        dead.append(q)
            for q in dead:
                self.clients.discard(q)

    def schedule_shutdown(self, delay: float = 0.8) -> None:
        with self.lock:
            if self.beacon_timer:
                self.beacon_timer.cancel()
                self.beacon_timer = None

        def _do():
            self.stop_event.set()
            srv = self.server
            if srv is not None:
                try:
                    srv.shutdown()
                except Exception:
                    pass
        t = threading.Timer(delay, _do)
        t.daemon = True
        t.start()

    def schedule_beacon_close(self, delay: float = 6.0, source: str = "tab_closed") -> None:
        """If the user closes the browser tab on ANY step and doesn't reload within `delay` seconds,
        close cleanly and return session control to the coding agent so production continues in chat."""
        with self.lock:
            if self.beacon_timer:
                self.beacon_timer.cancel()

            def _check():
                with self.lock:
                    active = len(self.clients)
                if active > 0:
                    return
                st = load_state(self.root)
                if not st.get("close_requested"):
                    st["status"] = "closed"
                    st["close_requested"] = True
                    st["close_reason"] = source
                    st["closed_at"] = common.now_iso()
                    push_activity(st, "Studio tab closed — returning control to coding agent",
                                  f"Closed during step '{st.get('step')}'. Agent will continue directly in chat.", "done")
                    save_state(self.root, st)
                    append_event(self.root, "close_requested", {"source": source, "step": st.get("step")})
                    try:
                        export_static_html(self.root)
                    except Exception:
                        pass
                    self.schedule_shutdown(0.3)

            self.beacon_timer = threading.Timer(delay, _check)
            self.beacon_timer.daemon = True
            self.beacon_timer.start()

    def _dir_signature(self) -> str:
        """Fast fingerprint of project files + state.json to push live SSE updates automatically."""
        h = hashlib.md5()
        for rel in ("project.json", "model_tiers.json", "cost_quote.json", "studio/state.json", "logs/ledger.jsonl"):
            p = self.root / rel
            if p.is_file():
                try:
                    s = p.stat()
                    h.update(f"{rel}:{s.st_mtime_ns}:{s.st_size};".encode())
                except OSError:
                    pass
        for folder in ("briefs", "logs", "assets", "keyframes", "clips", "audio", "captions", "renders", "qa", "post", "strategy"):
            d = self.root / folder
            if not d.is_dir():
                continue
            for dp, dns, fns in os.walk(d):
                dns[:] = [x for x in dns if not x.startswith(".")]
                for fn in fns:
                    if fn.startswith("."):
                        continue
                    fp = Path(dp) / fn
                    try:
                        s = fp.stat()
                        h.update(f"{fn}:{s.st_mtime_ns}:{s.st_size};".encode())
                    except OSError:
                        pass
        return h.hexdigest()

    def watch_loop(self) -> None:
        self.last_sig = self._dir_signature()
        while not self.stop_event.is_set():
            time.sleep(1.1)
            if self.stop_event.is_set():
                break
            sig = self._dir_signature()
            if sig != self.last_sig:
                self.last_sig = sig
                try:
                    self.broadcast("state")
                except Exception:
                    pass


def make_handler(rt: StudioRuntime):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):  # quiet background server
            return

        def _valid_host(self) -> bool:
            host = (self.headers.get("Host") or "").split(":")[0].lower()
            return host in ("127.0.0.1", "localhost", "[::1]", "")

        def _check_token(self, query: dict) -> bool:
            tok = self.headers.get("X-Studio-Token") or (query.get("t") or [""])[0]
            return bool(tok) and secrets.compare_digest(tok, rt.token)

        def _send_json(self, status: int, obj: dict) -> None:
            raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self, limit: int = 2 * 1024 * 1024) -> dict | None:
            try:
                n = int(self.headers.get("Content-Length") or "0")
            except ValueError:
                return None
            if n < 0 or n > limit:
                return None
            raw = self.rfile.read(n) if n else b"{}"
            try:
                obj = json.loads(raw.decode("utf-8"))
                return obj if isinstance(obj, dict) else None
            except Exception:
                return None

        def do_GET(self):
            if not self._valid_host():
                return self._send_json(403, {"error": "forbidden_host"})
            parsed = urllib.parse.urlsplit(self.path)
            path = parsed.path
            query = urllib.parse.parse_qs(parsed.query)

            if path == "/studio/health":
                st = load_state(rt.root)
                return self._send_json(200, {"ok": True, "pid": os.getpid(), "step": st.get("step"),
                                             "status": st.get("status"), "project": str(rt.root),
                                             "version": SERVER_VERSION, "script": str(SCRIPT_PATH)})

            if path in ("/", "/index.html"):
                if not self._check_token(query):
                    return self._send_json(403, {"error": "missing_or_invalid_token"})
                st = load_state(rt.root)
                if not st.get("ever_connected"):
                    st["ever_connected"] = True
                    save_state(rt.root, st)
                html = render_html(rt.root, token=rt.token, live=True).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(html)
                return

            if not self._check_token(query):
                return self._send_json(403, {"error": "invalid_token"})

            if path == "/studio/state":
                return self._send_json(200, build_snapshot(rt.root, live=True))

            if path == "/studio/stream":
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "keep-alive")
                self.end_headers()
                q = rt.register()
                try:
                    init = f"event: state\ndata: {json.dumps(build_snapshot(rt.root, live=True), ensure_ascii=False)}\n\n"
                    self.wfile.write(init.encode("utf-8"))
                    self.wfile.flush()
                    while not rt.stop_event.is_set():
                        try:
                            msg = q.get(timeout=12.0)
                            self.wfile.write(msg)
                            self.wfile.flush()
                        except queue.Empty:
                            self.wfile.write(b": keepalive\n\n")
                            self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                finally:
                    rt.unregister(q)
                return

            if path == "/studio/file":
                rel = (query.get("p") or [""])[0]
                target = safe_resolve_inside(rt.root, rel)
                if not target or not target.is_file():
                    return self._send_json(404, {"error": "file_not_found"})
                self._serve_file_range(target)
                return

            return self._send_json(404, {"error": "not_found"})

        def _serve_file_range(self, target: Path) -> None:
            size = target.stat().st_size
            ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
            if target.suffix.lower() in (".md", ".srt", ".ass", ".jsonl"):
                ctype = "text/plain; charset=utf-8"
            rng = self.headers.get("Range")
            start, end = 0, size - 1
            partial = False
            if rng and rng.startswith("bytes="):
                m = re.match(r"bytes=(\d*)-(\d*)", rng)
                if m and size > 0:
                    s_str, e_str = m.groups()
                    if s_str:
                        req_start = int(s_str)
                        req_end = int(e_str) if e_str else size - 1
                    elif e_str:
                        suffix_len = int(e_str)
                        req_start = max(0, size - suffix_len) if suffix_len > 0 else size
                        req_end = size - 1
                    else:
                        req_start, req_end = size, -1
                    req_end = min(req_end, size - 1)
                    if 0 <= req_start <= req_end < size:
                        start, end = req_start, req_end
                        partial = True
                    else:
                        self.send_response(416)
                        self.send_header("Content-Range", f"bytes */{size}")
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                else:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
            length = max(0, end - start + 1) if size > 0 else 0
            self.send_response(206 if partial else 200)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(length))
            if partial:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            with open(target, "rb") as fh:
                fh.seek(start)
                left = length
                while left > 0:
                    chunk = fh.read(min(65536, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)

        def do_POST(self):
            if not self._valid_host():
                return self._send_json(403, {"error": "forbidden_host"})
            parsed = urllib.parse.urlsplit(self.path)
            path = parsed.path
            query = urllib.parse.parse_qs(parsed.query)
            if not self._check_token(query):
                return self._send_json(403, {"error": "invalid_token"})

            if path == "/studio/reprice":
                body = self._read_json()
                if body is None:
                    return self._send_json(400, {"error": "invalid_json"})
                try:
                    quote = reprice_plan(rt.root, body)
                    return self._send_json(200, {"ok": True, "quote": quote})
                except Exception as exc:
                    return self._send_json(500, {"ok": False, "error": str(exc)})

            if path == "/studio/select":
                body = self._read_json()
                if body is None:
                    return self._send_json(400, {"error": "invalid_json"})
                try:
                    result = apply_user_selection(rt.root, body)
                    rt.broadcast("state")
                    return self._send_json(200, {"ok": True, **result})
                except Exception as exc:
                    return self._send_json(500, {"ok": False, "error": str(exc)})

            if path == "/studio/upload":
                body = self._read_json(limit=36 * 1024 * 1024)
                if body is None:
                    return self._send_json(400, {"error": "invalid_json_or_too_large"})
                cat = str(body.get("category") or "references").strip().lower()
                if cat not in UPLOAD_CATEGORIES:
                    return self._send_json(400, {"error": f"invalid_category: {cat}"})
                raw_name = Path(str(body.get("filename") or "upload.bin")).name
                safe_name = re.sub(r"[^a-zA-Z0-9._-]+", "_", raw_name).strip("._") or "reference.png"
                if SECRET_NAME_PATTERNS.search(safe_name):
                    return self._send_json(400, {"error": "disallowed_filename"})
                b64 = str(body.get("data_base64") or "")
                if "," in b64 and b64.startswith("data:"):
                    b64 = b64.split(",", 1)[1]
                try:
                    raw = base64.b64decode(b64, validate=True)
                except Exception:
                    return self._send_json(400, {"error": "invalid_base64"})
                if len(raw) > MAX_UPLOAD_BYTES:
                    return self._send_json(413, {"error": "file_exceeds_25mb"})
                dst_dir = rt.root / "assets" / cat
                dst_dir.mkdir(parents=True, exist_ok=True)
                dst = dst_dir / safe_name
                if dst.exists():
                    dst = dst_dir / f"{dst.stem}_{secrets.token_hex(2)}{dst.suffix}"
                dst.write_bytes(raw)
                rel = dst.relative_to(rt.root).as_posix()
                st = load_state(rt.root)
                uploads = st.setdefault("wizard", {}).setdefault("uploaded_references", [])
                entry = {"rel_path": rel, "category": cat, "name": dst.name, "size_bytes": len(raw), "uploaded_at": common.now_iso()}
                uploads.append(entry)
                push_activity(st, f"Reference uploaded: {dst.name}", f"Saved to {rel}", "success")
                save_state(rt.root, st)
                append_event(rt.root, "asset_uploaded", entry)
                rt.broadcast("state")
                return self._send_json(200, {"ok": True, "file": entry})

            if path == "/studio/checkpoint":
                body = self._read_json()
                if body is None:
                    return self._send_json(400, {"error": "invalid_json"})
                st = load_state(rt.root)
                cp = st.get("checkpoint") or {}
                cp["resolved"] = True
                cp["resolved_at"] = common.now_iso()
                cp["response"] = body
                st["checkpoint"] = cp
                st["status"] = "generating"
                for p in st.get("phases") or []:
                    if p.get("status") == "needs_input":
                        p["status"] = "active"
                push_activity(st, f"Checkpoint approved: {cp.get('title') or 'Review'}", "Resuming studio pipeline…", "success")
                save_state(rt.root, st)
                append_event(rt.root, "checkpoint_resolved", {"id": cp.get("id"), "response": body})
                rt.broadcast("state")
                return self._send_json(200, {"ok": True, "checkpoint": cp})

            if path == "/studio/open-folder":
                body = self._read_json() or {}
                rel = body.get("path")
                target = safe_resolve_inside(rt.root, rel) if rel else rt.root
                if not target or not target.exists():
                    return self._send_json(404, {"error": "path_not_found"})
                reveal = bool(body.get("reveal", bool(rel)))
                ok, msg = open_os_path(target, reveal=reveal)
                st = load_state(rt.root)
                st["folder_opened"] = True
                st["folder_opened_at"] = common.now_iso()
                push_activity(st, "Opened project folder", str(target), "info")
                save_state(rt.root, st)
                append_event(rt.root, "folder_opened", {"path": str(target), "ok": ok})
                rt.broadcast("state")
                return self._send_json(200, {"ok": ok, "message": msg, "path": str(target)})

            if path == "/studio/close":
                body = self._read_json() or {}
                src = str(body.get("source") or "button")
                st = load_state(rt.root)
                step_before = st.get("step")
                st["status"] = "closed"
                st["close_requested"] = True
                st["close_reason"] = src
                st["closed_at"] = common.now_iso()
                if src == "plain_language_handoff":
                    push_activity(st, "Returning to coding agent for plain-language brief",
                                  "User chose to describe the video directly in chat.", "done")
                else:
                    push_activity(st, "Studio closed — returning to coding agent", "All results synced cleanly.", "done")
                save_state(rt.root, st)
                premiere_path = None
                if step_before in ("production", "premiere"):
                    try:
                        premiere_path = str(export_static_html(rt.root))
                        st["premiere_html"] = premiere_path
                        save_state(rt.root, st)
                    except Exception:
                        pass
                append_event(rt.root, "close_requested", {"source": src, "step": step_before})
                rt.broadcast("closed", {"closed": True, "source": src, "step": step_before, "premiere_html": premiere_path})
                rt.schedule_shutdown(0.8)
                return self._send_json(200, {"ok": True, "closed": True, "source": src, "step": step_before, "premiere_html": premiere_path})

            if path == "/studio/client-error":
                body = self._read_json() or {}
                err_msg = str(body.get("error") or "Unknown UI error")[:400]
                st = load_state(rt.root)
                st["status"] = "closed"
                st["close_requested"] = True
                st["close_reason"] = "ui_error"
                st["error_detail"] = err_msg
                st["closed_at"] = common.now_iso()
                push_activity(st, "Studio UI encountered an error — handing back to coding agent", err_msg, "error")
                save_state(rt.root, st)
                append_event(rt.root, "ui_error", {"error": err_msg, "step": st.get("step")})
                rt.broadcast("closed", {"closed": True, "reason": "ui_error"})
                rt.schedule_shutdown(0.4)
                return self._send_json(200, {"ok": True, "fallback_to_agent": True})

            if path == "/studio/beacon":
                if not rt.stop_event.is_set() and not load_state(rt.root).get("close_requested"):
                    rt.schedule_beacon_close(6.0, source="tab_closed")
                return self._send_json(200, {"ok": True})

            if path == "/studio/notify":
                body = self._read_json() or {}
                if body.get("shutdown"):
                    rt.broadcast("closed", {"closed": True})
                    rt.schedule_shutdown(0.25)
                    return self._send_json(200, {"ok": True, "shutting_down": True})
                rt.broadcast("state")
                return self._send_json(200, {"ok": True})

            return self._send_json(404, {"error": "not_found"})

    return Handler


def apply_user_selection(root: Path, body: dict) -> dict:
    """Apply the user's Wizard choices to project.json, cost_quote.json, and studio/state.json."""
    meta = common.project_meta(root)
    if not meta:
        meta = {"name": root.name, "slug": common.slugify(root.name), "created": common.now_iso()}

    if body.get("title"):
        meta["name"] = str(body["title"]).strip()
    if body.get("type"):
        meta["type"] = str(body["type"]).strip()
    if body.get("canvas") in ("16:9", "9:16", "1:1"):
        meta["canvas"] = body["canvas"]
    if isinstance(body.get("platforms"), list) and body["platforms"]:
        meta["platforms"] = [str(x).strip().lower() for x in body["platforms"] if str(x).strip()]
    if isinstance(body.get("languages"), list) and body["languages"]:
        meta["languages"] = [str(x).strip() for x in body["languages"] if str(x).strip()]
    if body.get("voice_locale") is not None:
        vl = str(body["voice_locale"]).strip()
        if vl:
            meta["voice_locale"] = vl
            base_lang = vl.replace("_", "-").split("-")[0].lower()
            if base_lang and not meta.get("languages"):
                meta["languages"] = [base_lang]
        else:
            meta.pop("voice_locale", None)
    if body.get("budget_usd") is not None:
        try:
            meta["budget_usd"] = round(max(1.0, float(body["budget_usd"])), 2)
        except (TypeError, ValueError):
            pass

    quote = reprice_plan(root, body)
    meta["models"] = {k: v for k, v in (quote.get("models") or {}).items() if v}
    meta["models_tier"] = quote.get("tier") or "pro"
    meta["video_resolution"] = (quote.get("plan") or {}).get("resolution") or "720p"
    meta["lane"] = quote.get("lane") or "standard"
    meta["models_chosen_at"] = common.now_iso()
    raw_ac = body.get("auto_capture") if isinstance(body.get("auto_capture"), dict) else {}
    auto_capture = {
        "enabled": bool(raw_ac.get("enabled")),
        "target": str(raw_ac.get("target") or "").strip(),
        "instructions": str(raw_ac.get("instructions") or "").strip(),
    }
    meta["auto_capture"] = auto_capture
    if auto_capture["target"].startswith(("http://", "https://")) and not meta.get("product_url"):
        meta["product_url"] = auto_capture["target"]
    common.save_json(root / "project.json", meta)
    common.save_json(root / "cost_quote.json", quote)

    st = load_state(root)
    selections = {
        "approved_at": common.now_iso(),
        "title": meta.get("name"),
        "type": meta.get("type"),
        "canvas": meta.get("canvas"),
        "platforms": meta.get("platforms"),
        "languages": meta.get("languages"),
        "voice_locale": meta.get("voice_locale") or "",
        "budget_usd": meta.get("budget_usd"),
        "tier": meta.get("models_tier"),
        "resolution": meta.get("video_resolution"),
        "lane": meta.get("lane"),
        "models": meta.get("models"),
        "plan": quote.get("plan"),
        "quote_total_usd": quote.get("total_usd"),
        "quote_label": quote.get("label"),
        "creative_notes": str(body.get("creative_notes") or "").strip(),
        "voiceover_enabled": bool(body.get("voiceover_enabled", True)),
        "music_enabled": bool(body.get("music_enabled", True)),
        "captions_enabled": bool(body.get("captions_enabled", True)),
        "auto_capture": auto_capture,
        "uploaded_references": (st.get("wizard") or {}).get("uploaded_references") or [],
    }
    st["plan"] = quote.get("plan")
    st["wizard"] = {
        **(st.get("wizard") or {}),
        "selection_submitted": True,
        "submitted_at": selections["approved_at"],
        "selections": selections,
    }
    st["step"] = "production"
    st["status"] = "generating"
    st["headline"] = "Production approved — handing off to director"
    st["detail"] = f"{str(selections['tier']).upper()} tier locked ({selections['canvas']}, {selections['resolution']}) · Quote ${quote.get('total_usd', 0):.2f}."
    for p in st.get("phases") or []:
        if p["id"] == 0:
            p["status"] = "done"
            p["progress"] = 100
            p["detail"] = f"{str(selections['tier']).upper()} · ${quote.get('total_usd', 0):.2f}"
        elif p["id"] == 1 and p["status"] == "pending":
            p["status"] = "active"
            p["detail"] = (f"Auto-capturing screenshots from {auto_capture['target'] or 'local app'}…"
                           if auto_capture["enabled"] else "Preparing visual grounding & references…")
    push_activity(st, "Quote & studio plan approved",
                  f"{str(selections['tier']).upper()} tier ({selections['resolution']}, {selections['lane']} lane) · ${quote.get('total_usd', 0):.2f}",
                  "success")
    if auto_capture["enabled"]:
        push_activity(st, "Agent auto-capture requested",
                      f"Target: {auto_capture['target'] or 'local app / browser'}"
                      + (f" · {auto_capture['instructions']}" if auto_capture["instructions"] else ""),
                      "info")
    save_state(root, st)
    append_event(root, "selection_submitted", selections)
    return {"selections": selections, "quote": quote}


# ---------------------------------------------------------------- server lifecycle helpers
def _ping_server(info: dict) -> bool:
    return _server_health(info) is not None


def _server_health(info: dict) -> dict | None:
    """The running server's /studio/health answer, or None when nothing answers on its port."""
    port = info.get("port")
    if not port:
        return None
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/studio/health", timeout=1.2) as r:
            if r.status != 200:
                return None
            try:
                data = json.loads(r.read(65536).decode("utf-8"))
            except ValueError:
                data = {}
            return data if isinstance(data, dict) else {}
    except Exception:
        return None


def _outdated_server(health: dict) -> str | None:
    """Why a running Studio server must be replaced by this copy of the skill, or None if it is current.
    After a plugin update the old server keeps serving the old code (Claude Code even keeps each version in its
    own folder), so `start` restarts any server that another version or another copy of the skill launched."""
    theirs, script = health.get("version"), health.get("script")
    if theirs != SERVER_VERSION:
        return f"it runs {theirs or 'an older version'}, this skill is {SERVER_VERSION or 'unversioned'}"
    if script and script != str(SCRIPT_PATH):
        return f"it runs from {script}"
    return None


def _stop_for_restart(root: Path, info: dict, health: dict) -> None:
    """Stops an outdated server without telling its page that Studio closed: SIGTERM makes it exit quietly (no
    'closed' event, no state change), so the open tab just reconnects to the replacement."""
    pid = health.get("pid") or info.get("pid")
    try:
        os.kill(int(pid), signal.SIGTERM)
    except (TypeError, ValueError, OSError):
        _notify_server(root, {"shutdown": True})
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline and _server_health(info) is not None:
        time.sleep(0.1)
    sp = server_path(root)
    cur = load_json_opt(sp)
    if isinstance(cur, dict) and cur.get("pid") == info.get("pid"):
        try:
            sp.unlink()
        except OSError:
            pass


def _wait_port_free(port: int, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                s.bind(("127.0.0.1", port))
                return True
        except OSError:
            time.sleep(0.1)
    return False


def _notify_server(root: Path, payload: dict | None = None) -> bool:
    info = load_json_opt(server_path(root))
    if not isinstance(info, dict) or not info.get("port") or not info.get("token"):
        return False
    try:
        data = json.dumps(payload or {}).encode("utf-8")
        req = urllib.request.Request(
            f"http://127.0.0.1:{info['port']}/studio/notify",
            data=data,
            headers={"Content-Type": "application/json", "X-Studio-Token": info["token"]},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=2.0) as r:
            return r.status == 200
    except Exception:
        return False


def _pick_free_port(preferred: int = 0) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", preferred))
        return s.getsockname()[1]


# ---------------------------------------------------------------- CLI commands
def cmd_serve(a):
    root = Path(a.project).resolve()
    load_state(root, step=a.step, lang=a.lang)
    token = a.token or secrets.token_hex(16)
    port = int(a.port or 0) or _pick_free_port(0)
    rt = StudioRuntime(root, token)
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(rt))
    srv.daemon_threads = True
    rt.server = srv
    actual_port = srv.server_address[1]
    url = f"http://127.0.0.1:{actual_port}/?t={token}"
    common.save_json(server_path(root), {
        "pid": os.getpid(), "port": actual_port, "token": token, "url": url,
        "started_at": common.now_iso(), "project": str(root),
        "version": SERVER_VERSION, "script": str(SCRIPT_PATH),
    })

    def _on_sig(signum, frame):
        rt.schedule_shutdown(0.05)

    signal.signal(signal.SIGTERM, _on_sig)
    signal.signal(signal.SIGINT, _on_sig)

    watcher = threading.Thread(target=rt.watch_loop, daemon=True)
    watcher.start()
    try:
        srv.serve_forever(poll_interval=0.25)
    finally:
        rt.stop_event.set()
        try:
            srv.server_close()
        except Exception:
            pass
        sp = server_path(root)
        if sp.is_file():
            try:
                cur = common.load_json(sp, default={}) or {}
                if cur.get("pid") == os.getpid():
                    sp.unlink()
            except OSError:
                pass


def cmd_start(a):
    root = Path(a.project).resolve()
    if not (root / "project.json").is_file():
        common.die(f"No project.json in {root} — run init_project.py first.")
    st = load_state(root, step=a.step, lang=a.lang)
    if a.step and a.step in VALID_STEPS:
        st["step"] = a.step
        if a.step in ("brief", "tier", "quote") and st.get("status") == "closed":
            st["status"] = "setup"
            st["close_requested"] = False
    if a.lang and a.lang != "auto":
        st["ui_lang"] = a.lang.lower()[:2]
    save_state(root, st)

    existing = load_json_opt(server_path(root))
    health = _server_health(existing) if isinstance(existing, dict) else None
    replaced = None
    if health is not None:
        why = _outdated_server(health)
        if why is None:
            _notify_server(root)
            url = existing["url"]
            if not a.no_open:
                try:
                    webbrowser.open(url)
                except Exception:
                    pass
            print(json.dumps({"ok": True, "reused": True, "url": url, "port": existing["port"],
                              "pid": existing["pid"], "step": st["step"], "project": str(root),
                              "version": SERVER_VERSION}, indent=2))
            return
        # Same port and token, so a Studio tab that is already open reconnects to the new server by itself.
        replaced = {"previous_version": health.get("version"), "reason": why}
        _stop_for_restart(root, existing, health)
        if not a.port and existing.get("port") and _wait_port_free(int(existing["port"])):
            a.port = int(existing["port"])

    token = (existing or {}).get("token") if replaced and a.port else None
    token = token or secrets.token_hex(16)
    port = int(a.port or 0) or _pick_free_port(0)
    if a.foreground:
        a.token = token
        a.port = port
        cmd_serve(a)
        return

    cmd = [sys.executable, str(SCRIPT_PATH), "_serve", "--project", str(root),
           "--port", str(port), "--token", token, "--step", st["step"], "--lang", st["ui_lang"]]
    log_file = studio_dir(root) / "server.log"
    with open(log_file, "ab") as lf:
        kw: dict = {"stdin": subprocess.DEVNULL, "stdout": lf, "stderr": lf}
        if os.name == "nt":
            kw["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]
        else:
            kw["start_new_session"] = True
        proc = subprocess.Popen(cmd, **kw)

    deadline = time.monotonic() + 8.0
    info = None
    while time.monotonic() < deadline:
        cand = load_json_opt(server_path(root))
        if isinstance(cand, dict) and cand.get("pid") == proc.pid and _ping_server(cand):
            info = cand
            break
        if proc.poll() is not None:
            common.die(f"Studio server exited early (code {proc.returncode}); check {log_file}")
        time.sleep(0.12)
    if not info:
        common.die(f"Studio server did not become ready within 8s; check {log_file}")

    url = info["url"]
    opened = False
    if not a.no_open:
        try:
            opened = bool(webbrowser.open(url))
        except Exception:
            opened = False

    print(json.dumps({
        "ok": True, "reused": False, "url": url, "port": info["port"], "pid": info["pid"],
        "opened_browser": opened, "step": st["step"], "project": str(root), "version": SERVER_VERSION,
        **({"restarted_for_update": True, **replaced} if replaced else {}),
    }, indent=2))


def cmd_update(a):
    root = Path(a.project).resolve()
    st = load_state(root)
    if a.step:
        st["step"] = a.step
        if a.step == "premiere":
            st["status"] = "complete"
        elif a.step == "production" and st.get("status") != "closed":
            st["status"] = "generating"
    if a.headline is not None:
        st["headline"] = a.headline
    if a.detail is not None:
        st["detail"] = a.detail
    if a.summary is not None:
        st["summary"] = a.summary
    if a.phase is not None:
        for p in st.get("phases") or []:
            if p["id"] == a.phase:
                if a.phase_status:
                    p["status"] = a.phase_status
                if a.progress is not None:
                    p["progress"] = max(0, min(100, int(a.progress)))
                elif a.phase_status == "done":
                    p["progress"] = 100
                if a.detail is not None:
                    p["detail"] = a.detail
                if a.phase_status == "active" and not p.get("started_at"):
                    p["started_at"] = common.now_iso()
                if a.phase_status == "done":
                    p["completed_at"] = common.now_iso()
        if a.phase_status == "needs_input":
            st["status"] = "checkpoint"
    if a.clear_checkpoint:
        st["checkpoint"] = None
        if st.get("status") == "checkpoint":
            st["status"] = "generating"
    if a.checkpoint_json:
        try:
            cp = json.loads(a.checkpoint_json)
        except json.JSONDecodeError as exc:
            common.die(f"Invalid --checkpoint-json: {exc}")
        cp.setdefault("id", secrets.token_hex(4))
        cp["created_at"] = common.now_iso()
        cp["resolved"] = False
        cp["response"] = None
        st["checkpoint"] = cp
        st["status"] = "checkpoint"
        push_activity(st, f"Input requested: {cp.get('title') or 'Review'}", cp.get("prompt") or "", "warn")
    if a.log:
        push_activity(st, a.log, a.detail or "", a.log_kind or "info")
    elif a.headline:
        push_activity(st, a.headline, a.detail or "", "done" if a.phase_status == "done" else "info")
    save_state(root, st)
    pushed = _notify_server(root)
    closed = bool(st.get("close_requested") or st.get("status") == "closed")
    print(json.dumps({
        "ok": True, "pushed": pushed, "step": st.get("step"), "status": st.get("status"),
        "close_requested": closed, "close_reason": st.get("close_reason"),
        "fallback_to_agent": closed or (not pushed),
    }, indent=2))


def cmd_wait(a):
    root = Path(a.project).resolve()
    start_ts = time.monotonic()
    deadline = start_ts + float(a.timeout)
    conn_timeout = float(getattr(a, "connect_timeout", 0) or 0)
    target = a.wait_for
    last_health = 0.0
    had_server = server_path(root).is_file()

    def _emit_fallback(reason: str, st: dict, msg: str):
        _shutdown_clean(root)
        wiz = st.get("wizard") or {}
        spend = scan_spend(root)
        assets, _ = scan_assets(root)
        masters = [x["rel_path"] for x in assets if x["rel_path"].endswith("_master.mp4")]
        print(json.dumps({
            "event": "fallback_to_agent",
            "fallback_to_agent": True,
            "reason": reason,
            "step": st.get("step"),
            "status": "closed",
            "project": str(root),
            "message": msg,
            "error_detail": st.get("error_detail"),
            "selections": wiz.get("selections"),
            "folder_opened": bool(st.get("folder_opened")),
            "master_videos": masters,
            "assets_count": len(assets),
            "total_spent_usd": spend["spent_usd"],
            "tide_saved_usd": spend["saved_usd"],
        }, indent=2))

    while True:
        st = load_state(root)
        wiz = st.get("wizard") or {}
        cp = st.get("checkpoint") or {}
        if st.get("close_requested") or st.get("status") == "closed":
            reason = st.get("close_reason") or "closed"
            if target in ("close", "any") and reason != "ui_error":
                _shutdown_clean(root)
                spend = scan_spend(root)
                assets, _ = scan_assets(root)
                masters = [x["rel_path"] for x in assets if x["rel_path"].endswith("_master.mp4")]
                print(json.dumps({
                    "event": "closed", "status": "closed", "reason": reason, "project": str(root),
                    "folder_opened": bool(st.get("folder_opened")),
                    "master_videos": masters, "assets_count": len(assets),
                    "total_spent_usd": spend["spent_usd"], "tide_saved_usd": spend["saved_usd"],
                    "premiere_html": st.get("premiere_html"), "closed_at": st.get("closed_at"),
                }, indent=2))
                return
            fallback_msg = (
                "The user closed Studio to describe their video in plain language — continue the video workflow directly in chat."
                if reason == "plain_language_handoff"
                else "Tokentide Studio closed or reported an error — return session control to the coding agent and continue the video workflow directly in chat."
            )
            _emit_fallback(reason, st, fallback_msg)
            return

        if target in ("selection", "approval", "any") and wiz.get("selection_submitted"):
            print(json.dumps({
                "event": "selection_submitted", "status": st.get("status"), "project": str(root),
                "selections": wiz.get("selections"),
            }, indent=2))
            return

        if target in ("checkpoint", "any") and cp and cp.get("resolved"):
            if not a.checkpoint_id or cp.get("id") == a.checkpoint_id:
                print(json.dumps({
                    "event": "checkpoint_resolved", "id": cp.get("id"), "type": cp.get("type"),
                    "response": cp.get("response"), "resolved_at": cp.get("resolved_at"),
                }, indent=2))
                return

        now_m = time.monotonic()
        # Check if the Studio server died unexpectedly so wait never hangs
        if now_m - last_health >= 2.0:
            last_health = now_m
            info = load_json_opt(server_path(root))
            if isinstance(info, dict):
                had_server = True
                if not _ping_server(info):
                    st["status"] = "closed"
                    st["close_requested"] = True
                    st["close_reason"] = "server_unavailable"
                    save_state(root, st)
                    _emit_fallback("server_unavailable", st,
                                   "Local Studio server stopped unexpectedly — continue the workflow directly in the coding agent UI.")
                    return
            elif had_server:
                st["status"] = "closed"
                st["close_requested"] = True
                st["close_reason"] = "server_unavailable"
                save_state(root, st)
                _emit_fallback("server_unavailable", st,
                               "Local Studio server exited — continue the workflow directly in the coding agent UI.")
                return

        # If no browser ever opened/connected within --connect-timeout, return control cleanly to the coding agent
        if conn_timeout > 0 and not st.get("ever_connected") and (now_m - start_ts) >= conn_timeout:
            st["status"] = "closed"
            st["close_requested"] = True
            st["close_reason"] = "browser_not_connected"
            save_state(root, st)
            _emit_fallback("browser_not_connected", st,
                           "No browser connected to Studio — returning control to the coding agent to continue in chat.")
            return

        if now_m >= deadline:
            _emit_fallback("timeout", st,
                           "Timed out waiting for Studio UI — returning control to the coding agent to continue in chat.")
            return
        time.sleep(max(0.15, float(a.poll)))


def cmd_complete(a):
    root = Path(a.project).resolve()
    st = load_state(root)
    if a.spec:
        try:
            st["primary_vid"] = common.Spec(a.spec).vid
        except SystemExit:
            st["primary_vid"] = Path(a.spec).stem
    st["step"] = "premiere"
    st["status"] = "complete"
    st["checkpoint"] = None
    st["headline"] = a.headline or "Your studio video is ready for premiere"
    st["detail"] = a.detail or "Watch the master cut, inspect every produced asset, and open your project folder."
    if a.summary:
        st["summary"] = a.summary
    for p in st.get("phases") or []:
        if p["status"] in ("active", "needs_input") or p["id"] in (0, 5, 9, 10, 11):
            p["status"] = "done"
            p["progress"] = 100
    push_activity(st, "Premiere ready — all deliverables packaged",
                  a.summary or "Open the output folder to access every asset.", "done")
    save_state(root, st)
    premiere_path = export_static_html(root)
    st["premiere_html"] = str(premiere_path)
    save_state(root, st)
    pushed = _notify_server(root)

    if a.wait_close and (pushed or _ping_server(load_json_opt(server_path(root)) or {})):
        w_args = argparse.Namespace(project=str(root), wait_for="close", timeout=a.timeout, poll=0.35, checkpoint_id=None)
        cmd_wait(w_args)
        return

    spend = scan_spend(root)
    assets, _ = scan_assets(root)
    masters = [x["rel_path"] for x in assets if x["rel_path"].endswith("_master.mp4")]
    print(json.dumps({
        "ok": True, "pushed": pushed, "step": "premiere", "status": "complete",
        "premiere_html": str(premiere_path), "master_videos": masters,
        "assets_count": len(assets), "total_spent_usd": spend["spent_usd"], "tide_saved_usd": spend["saved_usd"],
    }, indent=2))


def cmd_status(a):
    root = Path(a.project).resolve()
    st = load_state(root)
    info = load_json_opt(server_path(root))
    running = isinstance(info, dict) and _ping_server(info)
    spend = scan_spend(root)
    assets, _ = scan_assets(root)
    out = {
        "running": running,
        "url": info.get("url") if running else None,
        "pid": info.get("pid") if running else None,
        "step": st.get("step"),
        "status": st.get("status"),
        "selection_submitted": bool((st.get("wizard") or {}).get("selection_submitted")),
        "checkpoint_pending": bool((st.get("checkpoint") or {}) and not (st.get("checkpoint") or {}).get("resolved")),
        "folder_opened": bool(st.get("folder_opened")),
        "close_requested": bool(st.get("close_requested")),
        "assets_count": len(assets),
        "spent_usd": spend["spent_usd"],
        "tide_saved_usd": spend["saved_usd"],
    }
    if a.json:
        print(json.dumps(out, indent=2))
    else:
        print(f"Studio: {'RUNNING ' + str(out['url']) if running else 'STOPPED'}  "
              f"step={out['step']}  status={out['status']}  assets={out['assets_count']}  "
              f"spent=${out['spent_usd']:.2f}  close_requested={out['close_requested']}")


def _shutdown_clean(root: Path) -> bool:
    info = load_json_opt(server_path(root))
    stopped = _notify_server(root, {"shutdown": True})
    if not stopped and isinstance(info, dict) and info.get("pid"):
        try:
            os.kill(int(info["pid"]), signal.SIGTERM)
            stopped = True
        except OSError:
            pass
    sp = server_path(root)
    if sp.is_file():
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and sp.is_file():
            time.sleep(0.1)
        if sp.is_file():
            try:
                sp.unlink()
            except OSError:
                pass
    return stopped


def cmd_stop(a):
    root = Path(a.project).resolve()
    st = load_state(root)
    st["status"] = "closed"
    st["close_requested"] = True
    st["closed_at"] = st.get("closed_at") or common.now_iso()
    save_state(root, st)
    stopped = _shutdown_clean(root)
    print(json.dumps({"ok": True, "stopped": stopped, "project": str(root)}, indent=2))


def cmd_export(a):
    root = Path(a.project).resolve()
    out = export_static_html(root, Path(a.out) if a.out else None)
    print(json.dumps({"ok": True, "path": str(out)}, indent=2))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    st = sub.add_parser("start", help="launch the interactive Tokentide Studio HTML server")
    st.add_argument("--project", required=True)
    st.add_argument("--step", choices=VALID_STEPS, default="brief")
    st.add_argument("--lang", default="auto", help="auto|en|es")
    st.add_argument("--port", type=int, default=0)
    st.add_argument("--no-open", action="store_true", help="do not open the system browser automatically")
    st.add_argument("--foreground", action="store_true", help="run in foreground instead of background daemon")

    sv = sub.add_parser("_serve", help=argparse.SUPPRESS)
    sv.add_argument("--project", required=True)
    sv.add_argument("--step", default="brief")
    sv.add_argument("--lang", default="auto")
    sv.add_argument("--port", type=int, default=0)
    sv.add_argument("--token", default="")

    up = sub.add_parser("update", help="push live phase progress, logs, or an interactive checkpoint")
    up.add_argument("--project", required=True)
    up.add_argument("--step", choices=VALID_STEPS)
    up.add_argument("--phase", type=int)
    up.add_argument("--phase-status", choices=("pending", "active", "done", "skipped", "error", "needs_input"))
    up.add_argument("--progress", type=int)
    up.add_argument("--headline")
    up.add_argument("--detail")
    up.add_argument("--summary")
    up.add_argument("--log")
    up.add_argument("--log-kind", choices=("info", "success", "warn", "error", "done"), default="info")
    up.add_argument("--checkpoint-json", help="JSON object for an interactive user checkpoint")
    up.add_argument("--clear-checkpoint", action="store_true")

    wa = sub.add_parser("wait", help="wait for user selection, checkpoint decision, or Studio close")
    wa.add_argument("--project", required=True)
    wa.add_argument("--for", dest="wait_for", required=True, choices=("selection", "approval", "checkpoint", "close", "any"))
    wa.add_argument("--checkpoint-id")
    wa.add_argument("--timeout", type=int, default=1800)
    wa.add_argument("--connect-timeout", type=int, default=90,
                    help="seconds to wait for a browser to connect before returning control to the coding agent (0=off)")
    wa.add_argument("--poll", type=float, default=0.35)

    co = sub.add_parser("complete", help="switch Studio to Premiere & Asset Vault finale")
    co.add_argument("--project", required=True)
    co.add_argument("--spec")
    co.add_argument("--headline")
    co.add_argument("--detail")
    co.add_argument("--summary")
    co.add_argument("--wait-close", action="store_true", help="block until user clicks Close Studio & Return to Agent")
    co.add_argument("--timeout", type=int, default=1800)

    su = sub.add_parser("status", help="check Studio status without blocking")
    su.add_argument("--project", required=True)
    su.add_argument("--json", action="store_true")

    ex = sub.add_parser("export", help="export a standalone offline HTML premiere & asset vault")
    ex.add_argument("--project", required=True)
    ex.add_argument("--out")

    sp = sub.add_parser("stop", help="shut down the local Studio server")
    sp.add_argument("--project", required=True)

    a = ap.parse_args()
    {"start": cmd_start, "_serve": cmd_serve, "update": cmd_update, "wait": cmd_wait,
     "complete": cmd_complete, "status": cmd_status, "export": cmd_export, "stop": cmd_stop}[a.cmd](a)


if __name__ == "__main__":
    main()
