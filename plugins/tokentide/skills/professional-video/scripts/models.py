#!/usr/bin/env python3
"""Live model catalog (Tokentide, proxying Venice): model levels, the user's own picks, and total quotes.

New image and video models ship constantly, so never hard-code one. Every new request starts with one
question: does the user name the models, or do we recommend them? Specs refer to the picks by alias
("@i2v", "@keyframe", ...), so switching models is one command.

  tiers      recommend: Essential / Pro / Max per job from the 30 most recent models of each job, rated by the
             Arena leaderboard (arena.ai's open dataset, CC BY 4.0: video and images; fetched and cached in
             arena.json) or by the skill's own estimate (voices, music), and priced by Tokentide (live quotes for
             video and music, catalog prices for images and voices). Each level is a point on the price/quality
             frontier: Essential = best rated among the cheapest, Pro = best rated in the middle price band,
             Max = best rated at any price. Writes model_tiers.md/.json with a cost per level.
  match      the user names models: finds them in the live catalog ("Kling 4", "nano banana 2.1"), per job,
             or says they are not available on Tokentide and lists the closest ones
  cost       total price for a planned batch with the chosen models (or --tier): a QUOTE when every line is
             priced live by Tokentide, otherwise an ESTIMATE (and says why)
  choose     store picks in project.json "models":  choose --project P --tier pro  |  choose --project P i2v=<id> ...
  recommend  detailed options per job (Premium / Alt premium / Balanced / Budget / Newest / Private)
  list       catalog table, filters --type/--find; --out caches the raw JSON (models.json)
  show ID    accepted durations, resolutions and aspect ratios, then the full JSON entry (--json: JSON only)

Jobs: keyframe (product into scene, edit models) · scene (image generation) · i2v (image-to-video) ·
      i2v_audio (image-to-video with native audio) · r2v (reference-to-video: characters/objects) ·
      t2v (text-to-video, product-free B-roll) · upscale (video upscale) · tts (voice-over) · music · sfx
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import common
import apiclient as api

TYPES = ["text", "image", "video", "tts", "asr", "upscale", "inpaint", "embedding", "music"]
JOBS = {
    "keyframe": ("image", "Keyframe: real product composited into a scene (edit / multi-edit)"),
    "scene": ("image", "Scene / background image generation (no product)"),
    "i2v": ("video", "Product image-to-video (audio off; VO/music added in post)"),
    "i2v_audio": ("video", "Image-to-video with native sound (pours, clicks, ambience)"),
    "r2v": ("video", "Reference-to-video: consistent characters / objects across shots"),
    "t2v": ("video", "Text-to-video: product-free B-roll"),
    "upscale": ("video", "Video upscale (finishing)"),
    "tts": ("tts", "Voice-over (TTS)"),
    "music": ("music", "Original background music (rights-safe)"),
    "sfx": ("music", "Sound effects (whooshes, pops, pours)"),
}
# Rough quality prior per family (Nov 2026). Only a tie-breaker: leaderboard --ranks override it, and
# unknown/new families start mid-pack so new releases are never buried.
FAMILY_PRIOR = {
    "veo": 3.0, "sora": 3.0, "kling": 2.8, "kling-o": 2.8, "seedance": 2.8, "runway": 2.4, "hailuo": 2.4,
    "minimax": 2.4, "wan": 2.3, "gemini-omni": 2.3, "luma": 2.2, "ray": 2.2, "vidu": 2.1, "grok-imagine": 2.0,
    "hunyuan": 2.0, "ltx": 1.9, "pika": 1.8,
    "nano-banana": 2.9, "gpt-image": 2.9, "seedream": 2.7, "flux": 2.5, "qwen-image": 2.4, "ideogram": 2.3,
    "recraft": 2.3, "luma-uni": 2.2, "hidream": 2.0, "firered": 1.8, "chroma": 1.6, "z-image": 1.6,
    "venice-sd": 1.5,
}
DEFAULT_PRIOR = 2.3
LANE = "standard"  # price lane used for image prices and quotes (--lane)
NATIVE_AUDIO_FAMILIES = {"veo", "seedance", "kling", "kling-o", "ltx", "sora", "wan", "gemini-omni"}
TIER_WORDS = {"premium": r"ultra|max|full|pro|premium|prime|master|hd",
              "fast": r"fast|turbo|flash|mini|lite|draft|schnell|distilled|lightning"}
STOP_TOKENS = {"video", "edit", "private", "basic", "i2v", "t2v", "r2v", "v2v", "upscale", "standard", "std", "public"}

# The three levels offered to the user (references/models.md has the wording in each language).
LEVELS = ("essential", "pro", "max")
LEVEL_NAMES = {"essential": "Essential", "pro": "Pro", "max": "Max"}
LEVEL_WHY = {"essential": "best rated among the low-cost models", "pro": "best rated in the middle price range",
             "max": "best rated at any price"}
# Jobs that get a level pick (video, images, voice, music, sound effects) and the leaderboard each uses.
TIER_JOBS = ("i2v", "keyframe", "scene", "tts", "music", "sfx")
BOARDS = {"i2v": "video", "i2v_audio": "video", "r2v": "video", "t2v": "video_t2v", "keyframe": "image_edit",
          "scene": "image", "tts": "tts", "music": "music", "sfx": "sfx"}
BOARD_FALLBACK = {"video_t2v": "video"}
# Quality ratings: the Arena leaderboard (arena.ai), published as an open dataset under CC BY 4.0, read through
# Hugging Face's dataset viewer (plain JSON; no website scraping). board -> (what it rates, dataset subset,
# categories in order of preference). Product images use the multi-image editing category (a real product placed
# into a scene), else image editing overall. Arena rates no voice or music models: those levels use the skill's
# own estimate (AUDIO_PRIOR).
ARENA_BOARDS = {
    "video": ("turning an image into video", "image_to_video", ("overall",)),
    "image_edit": ("editing with several input images", "image_edit", ("multi_image_edit", "overall")),
    "image": ("creating images from text", "text_to_image", ("overall",)),
    "video_t2v": ("turning text into video", "text_to_video", ("overall",)),
}
# Tokentide daily Pareto API categories (Artificial Analysis Media API v2 + Arena CC BY 4.0):
# covers image, image edit, video, AND voice/music (replacing hardcoded AUDIO_PRIOR when available).
PARETO_BOARDS = {
    "video": ("turning an image into video", "video_i2v"),
    "video_t2v": ("turning text into video", "video_t2v"),
    "image": ("creating images from text", "image"),
    "image_edit": ("editing with several input images", "image_edit"),
    "tts": ("text-to-speech voice-over", "tts"),
    "music": ("original music generation", "music"),
}
PARETO_CREDIT = ("Quality ratings: Tokentide daily Pareto API combining Artificial Analysis "
                 "(https://artificialanalysis.ai/) and Arena open leaderboards (CC BY 4.0, "
                 "https://huggingface.co/datasets/lmarena-ai/leaderboard-dataset) with Tokentide's live prices.")
ARENA_DATASET = "lmarena-ai/leaderboard-dataset"
ARENA_DATASET_URL = "https://huggingface.co/datasets/lmarena-ai/leaderboard-dataset"
ARENA_ROWS_URL = "https://datasets-server.huggingface.co"  # TOKENTIDE_ARENA_URL overrides it (self-test)
ARENA_CREDIT = ("Quality ratings for video and images: Arena leaderboard (arena.ai), from its open dataset under "
                "CC BY 4.0 (" + ARENA_DATASET_URL + "), combined with Tokentide's prices by this skill; Arena does not "
                "endorse these recommendations. Voice and music levels are the skill's own estimate.")
ARENA_MAX_AGE_H = 24
# Models the skill never picks by default (levels, options, suggestions), with the variant it uses instead. Only an
# explicit request from the user for that exact model selects one (models.py choose warns).
NOT_DEFAULT = {"elevenlabs-tts-v4": "elevenlabs-tts-v4-turbo"}
# Target video clip resolution per tier (all model picks come dynamically from the live Tokentide Pareto frontier,
# with Max additionally requiring >=1080p video capability — never hardcoded model IDs).
TIER_RESOLUTION = {"essential": "720p", "pro": "720p", "default": "720p", "max": "1080p"}
NEW_UNRATED_MAX_DAYS = 30  # surface newly launched catalog models (<30d old) awaiting AA/Arena benchmarks
# The skill's own estimate for jobs no leaderboard rates (Nov 2026): a rough quality prior per maker or model
# family, matched on the model id (first match wins). Recency (newest version first, 🆕 bonus) and tier words
# (hd/max vs turbo/flash) adjust it. It ranks; it does not measure.
# A key with a version names one model: its score is final (no tier-word adjustment); a family key is adjusted.
AUDIO_PRIOR = {
    "tts": [("elevenlabs-tts-v4-turbo", 3.6), ("elevenlabs", 2.9), ("gemini", 2.7), ("inworld", 2.7), ("minimax", 2.6),
            ("gradium", 2.5), ("xai", 2.4), ("chatterbox", 2.3), ("orpheus", 2.1), ("qwen", 2.0), ("kokoro", 1.9)],
    "music": [("lyria", 3.1), ("elevenlabs", 3.0), ("minimax", 2.7), ("sonilo", 2.4),
              ("stable-audio", 2.3), ("ace-step", 2.2)],
    "sfx": [("elevenlabs", 3.2), ("sonilo", 2.5), ("mmaudio", 2.2)],
}
BG_REMOVE_LIST_USD = 0.03  # /image/background-remove (bria-bg-remover, not in the catalog): flat list price
# A planned batch, priced by `cost` and `tiers` (override with the flags of the same name).
PLAN = {"videos": 3, "shots": 3, "takes": 2, "clip_seconds": 5, "resolution": "1080p", "audio_shots": 1,
        "keyframes": 3, "scenes": 3, "vo_chars": 260, "music_seconds": 20, "music_cues": 0, "sfx": 2,
        "sfx_seconds": 2, "cutouts": 2}


# ---------------------------------------------------------------- catalog
def fetch(kind: str) -> list:
    try:
        j = api.get(f"/models?type={kind}", retries=3).json()
    except api.APIError as e:
        if e.status in (400, 404, 422):
            return []
        raise
    data = j.get("data", []) if isinstance(j, dict) else j
    for m in data:
        if kind != "all":
            m.setdefault("type", kind)
    return data


def fetch_all(kind: str) -> list:
    if kind != "all":
        return fetch(kind)
    data = fetch("all")
    have = {m.get("type") for m in data}
    for t in TYPES:
        if t not in have:
            data += fetch(t)
    seen, out = set(), []
    for m in data:
        if m.get("id") not in seen:
            seen.add(m.get("id"))
            out.append(m)
    return out


def catalog(a) -> list:
    if getattr(a, "cache", None):
        return list(common.load_models(path=a.cache).values())
    models = fetch_all("all")
    out = getattr(a, "out", None)
    if not out and getattr(a, "project", None):
        out = Path(a.project) / "models.json"
    if out:
        common.save_json(out, {"fetched": common.now_iso(), "data": models})
        common.log(f"cached {len(models)} models -> {out}")
    return models


# ---------------------------------------------------------------- traits
def spec(m) -> dict:
    return m.get("model_spec") or {}


def tt(m) -> dict:
    return m.get("tokentide") or {}


def tt_multiplier(m, lane="standard"):
    v = (tt(m).get(lane) or {}).get("multiplier") if isinstance(tt(m).get(lane), dict) else None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def display_name(m) -> str:
    return str(spec(m).get("name") or m.get("id"))


def privacy(m) -> str:
    p = tt(m).get("privacy_tier") or spec(m).get("privacy") or spec(m).get("privacyLevel")
    if p:
        return str(p).lower()
    traits = [str(t).lower() for t in spec(m).get("traits") or []]
    return "private" if any("private" in t for t in traits) or m.get("id", "").endswith("-private") else "?"


def video_mode(m) -> str:
    mid = m["id"].lower()
    if "upscale" in mid:
        return "upscale"
    if "motion-control" in mid:
        return "motion"
    if "reference-to-video" in mid or mid.endswith("-r2v"):
        return "r2v"
    if "image-to-video" in mid or mid.endswith("-i2v"):
        return "i2v"
    if "text-to-video" in mid or mid.endswith("-text") or mid.endswith("-t2v"):
        return "t2v"
    if "edit-video" in mid or "video-to-video" in mid or mid.endswith("-v2v"):
        return "v2v"
    mt = str(spec(m).get("model_type") or spec(m).get("modelType") or
             (spec(m).get("constraints") or {}).get("model_type") or "").lower()
    for key, mode in (("reference", "r2v"), ("image", "i2v"), ("text", "t2v"), ("video", "v2v")):
        if key in mt:
            return mode
    return "?"


def image_kind(m) -> str:
    if m.get("type") == "inpaint":  # Venice's type for edit / multi-edit models
        return "edit"
    mid = m["id"].lower()
    if "upscal" in mid:
        return "upscale"
    if "background" in mid or "bg-remove" in mid or "remove-bg" in mid:
        return "bg"
    caps = {k.lower(): v for k, v in (spec(m).get("capabilities") or {}).items()}
    if "edit" in mid or "inpaint" in mid or caps.get("supportsedit") or caps.get("supportsimageedit"):
        return "edit"
    return "gen"


def audio_kind(m) -> str:
    """What a model of type "music" (Tokentide's queued audio route) makes: music, sfx, tts (a voice read from
    text, e.g. ElevenLabs TTS v4 Turbo or Seed Audio 1.0) or other (voice changer)."""
    mid = m["id"].lower()
    ms = spec(m)
    if ms.get("voice_changer") or re.search(r"voice[-_ ]?changer|speech[-_ ]?to[-_ ]?speech", mid):
        return "other"
    if re.search(r"(^|[-_])tts([-_]|$)|text[-_]to[-_]speech", mid):
        return "tts"
    if re.search(r"sfx|sound[-_ ]?effect|text[-_]to[-_]audio", mid):
        return "sfx"
    if ms.get("default_voice") or ms.get("voices"):
        return "tts"
    return "music"


def queued_tts(m) -> bool:
    """TTS models served through the queued audio route (/audio/quote|queue|retrieve) rather than /audio/speech."""
    return m.get("type") == "music" and audio_kind(m) == "tts"


def tier(mid: str) -> str:
    t = mid.lower()
    for name, pat in TIER_WORDS.items():  # premium is checked first
        if re.search(rf"(^|[-_.])({pat})($|[-_.])", t):
            return name
    return "standard"


def family_version(mid: str):
    """'veo3.1-full-image-to-video' -> ('veo', (3, 1)); 'kling-o3-pro-…' -> ('kling-o', (3,));
    'gpt-image-2-edit' -> ('gpt-image', (2,)); 'nano-banana-pro-edit' -> ('nano-banana', ())."""
    base = re.sub(r"(image|text|reference)-to-video|edit-video|video-to-video|motion-control", "", mid.lower())
    toks = [t for t in re.split(r"[-_]", base) if t]
    tierpat = f"{TIER_WORDS['premium']}|{TIER_WORDS['fast']}"
    fam, rest = [], []
    for i, tok in enumerate(toks):
        if re.search(r"\d", tok):
            alpha = re.match(r"[a-z]+", tok)
            if alpha and alpha.group() not in ("v", "gen", "ver") and not re.fullmatch(r"\d+(k|p|b|fps)", tok):
                fam.append(alpha.group())  # veo3.1 -> veo, o3 -> o, sd35 -> sd
            rest = toks[i:]
            break
        if tok in STOP_TOKENS or re.fullmatch(tierpat, tok):
            continue
        fam.append(tok)
    family = "-".join(fam) or (toks[0] if toks else mid)
    nums = []
    for tok in rest:
        if re.fullmatch(r"\d+(k|p|b|fps)|\d+\.\d+b", tok):
            continue  # resolution / parameter-size tokens are not versions
        nums += [int(x) for x in re.findall(r"\d+", tok)]
        if len(nums) >= 2:
            break
    return family, tuple(nums[:2])


def res_px(s) -> float:
    s = str(s).lower()
    return {"8k": 4320, "4k": 2160, "2k": 1440, "1k": 1080}.get(s, num(s))


def bool_caps(m, *needles) -> bool | None:
    vals = [v for v in common.spec_lookup(m, *needles).values() if isinstance(v, bool)]
    return any(vals) if vals else None


def lists(m, needle):
    for v in common.spec_lookup(m, needle).values():
        if isinstance(v, list) and v:
            return [str(x) for x in v]
    return []


def num(s) -> float:
    x = re.search(r"\d+(?:\.\d+)?", str(s))
    return float(x.group()) if x else 0.0


def created(m):
    c = m.get("created") or spec(m).get("created") or spec(m).get("releaseDate")
    try:
        if isinstance(c, (int, float)):
            return dt.datetime.fromtimestamp(c / 1000 if c > 1e12 else c, dt.timezone.utc)
        if isinstance(c, str) and c:
            return dt.datetime.fromisoformat(c.replace("Z", "+00:00"))
    except (ValueError, OSError):
        pass
    return None


def image_price(m, prefer_res=None):
    """Default image list price aligned with Tokentide's /v1/models/pareto (defaultResolution / 1K first)."""
    flat = common.flatten(spec(m).get("pricing") or {})
    flat = {k: v for k, v in flat.items() if "upscale" not in k.lower() and "inputimages" not in k.lower()}
    nums = {k.lower(): float(v) for k, v in flat.items() if isinstance(v, (int, float)) and "usd" in k.lower()}
    if not nums:
        nums = {k.lower(): float(v) for k, v in flat.items() if isinstance(v, (int, float)) and "diem" not in k.lower()}
    cons = spec(m).get("constraints") or {}
    default_res = str(cons.get("defaultResolution") or "").lower()
    default_q = str(cons.get("defaultQuality") or "").lower()
    hints = []
    if prefer_res:
        hints.append(str(prefer_res).lower())
    if default_res and default_res not in hints:
        hints.append(default_res)
    for h in ("1k", "generation", "inpaint", "high", "2k"):
        if h not in hints:
            hints.append(h)
    for hint in hints:
        hits = [v for k, v in nums.items() if hint in k]
        if hits:
            if default_q:
                qhits = [v for k, v in nums.items() if hint in k and default_q in k]
                if qhits:
                    return max(qhits)
            return max(hits)
    return max(nums.values()) if nums else None


def extra_input_price(m):
    """List price per input image beyond the included ones (some edit models charge for a second image)."""
    pr = (spec(m).get("pricing") or {}).get("inputImages") or {}
    try:
        return float((pr.get("additional") or {}).get("usd")), int(pr.get("included") or 1)
    except (TypeError, ValueError):
        return 0.0, 1


def tts_price_1k(m, lane="standard"):
    """(Tokentide price, list price) per 1,000 characters of voice-over, from the catalog."""
    mult = tt_multiplier(m, lane)
    pricing = spec(m).get("pricing") or {}
    lst = None
    try:
        if isinstance(pricing.get("per_thousand_characters"), dict):
            lst = float(pricing["per_thousand_characters"]["usd"])
        elif isinstance(pricing.get("input"), dict):  # /audio/speech models: USD per 1M characters
            lst = float(pricing["input"]["usd"]) / 1000
    except (KeyError, TypeError, ValueError):
        lst = None
    lane_prices = tt(m).get(lane) if isinstance(tt(m).get(lane), dict) else {}
    try:
        if lane_prices.get("per_unit") and "1m" in str(lane_prices.get("unit") or "").lower():
            return float(lane_prices["per_unit"]) / 1000, lst
    except (TypeError, ValueError):
        pass
    if lst is None:
        return None, None
    return (round(lst * mult, 6) if mult else lst), lst


# ---------------------------------------------------------------- leaderboard ratings (Arena) and name matching
GENERIC_WORDS = {"video", "image", "images", "edit", "editing", "tts", "text", "to", "speech", "audio", "model",
                 "i2v", "t2v", "r2v", "reference", "basic", "private", "and", "the", "v", "full", "quality"}
VENDOR_WORDS = {"eleven", "minimax", "dreamina", "bytedance", "google", "openai", "xai", "alibaba", "tencent",
                "kuaishou", "microsoft", "bfl"}
SYNONYMS = {"elevenlabs": "eleven"}
PREFIX_WORDS = {"gemini"}  # 'Gemini Nano Banana 2.1' (leaderboard) is 'Nano Banana 2.1' (catalog)


def _name_tokens(text: str) -> list:
    x = re.sub(r"\beleven[\s_-]*labs\b", "elevenlabs", text)  # 'Eleven Labs' as users write it
    x = re.sub(r"\b\d+(?:\.\d+)?[mb]\b", " ", x)  # parameter sizes: 82M, 1.7B
    x = re.sub(r"\b\d{3,4}p\b|\b[248]k\b|\b\d{4}-?\d{2}-?\d{2}\b", " ", x)  # resolutions, dates
    out = []
    for t in re.findall(r"[a-z]+|\d+(?:\.\d+)*", x):
        if t[0].isdigit():
            parts = [str(int(p)) for p in t.split(".")]
            while len(parts) > 1 and parts[-1] == "0":
                parts.pop()
            t = ".".join(parts)  # "3.0" -> "3", "02" -> "2"
        t = SYNONYMS.get(t, t)
        if t not in GENERIC_WORDS:
            out.append(t)
    return out


def name_key(name: str):
    """'Dreamina Seedance 2.5 (720p)' / 'Seedance 2.5' -> (('seedance', '2.5'), {'dreamina'}, (), ()). Text in
    brackets ('(Pro)', '(Medium)', '(nano-banana-pro, 2K)') is kept apart: it may be a qualifier or another name."""
    s = str(name or "").lower()
    s = re.sub(r"(?<=\d)-(?=\d)", ".", s) if re.fullmatch(r"[a-z0-9.\-_]+", s) else s  # ids: 'seedance-2-5' -> 2.5
    inner = re.findall(r"[\(\[]([^\)\]]*)[\)\]]", s)
    core = _name_tokens(re.sub(r"[\(\[][^\)\]]*[\)\]]", " ", s))
    parts = tuple(t for t in (tuple(_name_tokens(p)) for x in inner for p in x.split(",")) if len(t) >= 2)
    return (tuple(t for t in core if t not in VENDOR_WORDS), frozenset(t for t in core if t in VENDOR_WORDS),
            tuple(_name_tokens(" ".join(inner))), parts)


def _tokens_match_opt_v1(a, b) -> bool:
    sa, sb = sorted(a), sorted(b)
    if sa == sb and bool(sa):
        return True
    has_num = lambda xs: any(t and t[0].isdigit() for t in xs)
    def drop_v1(xs):
        rest = [t for t in xs if t != "1"]
        return rest if len(rest) == len(xs) - 1 and any(t and t[0].isalpha() for t in rest) else None
    if has_num(a) and not has_num(b):
        tr = drop_v1(a)
        if tr and sorted(tr) == sb:
            return True
    elif has_num(b) and not has_num(a):
        tr = drop_v1(b)
        if tr and sa == sorted(tr):
            return True
    return False


def same_model(lb, cat) -> bool:
    """A leaderboard name and a catalog name denote the same model: the same words in any order ('Gemini Omni
    1.1 Flash' = 'Gemini Omni Flash 1.1'), apart from vendor names (one side may omit them), an optional bracketed
    qualifier on the leaderboard side ('Kling 3.0 1080p (Pro)'), a codename in its brackets ('Gemini 3 Pro Image
    (nano-banana-pro, 2K)' = 'Nano Banana Pro'), optional standalone v1/1.0 ('Kokoro 82M v1.0' = 'Kokoro'), or a
    leading 'Gemini' ('Gemini Nano Banana 2.1')."""
    if not cat[0]:
        return False
    if lb[1] and cat[1] and not (lb[1] & cat[1]):
        return False  # 'Eleven Music v2.5' is not 'MiniMax Music 2.5'
    want = cat[0]

    def ok(core):
        if not core or not _tokens_match_opt_v1(core, want):
            return False
        # a bare version ('Eleven v4' -> '4') needs the vendor on both sides: 'TTS-1' is not 'xAI TTS v1'
        return any(t[0].isalpha() for t in core) or bool(lb[1] & cat[1])

    forms = [lb[0], lb[0] + lb[2] if lb[2] else ()] + list(lb[3] if len(lb) > 3 else ())
    if lb[0] and lb[0][0] in PREFIX_WORDS:
        forms.append(lb[0][1:])
    return any(ok(f) for f in forms)


def model_keys(m) -> list:
    keys = [name_key(display_name(m))]
    k = name_key(m.get("id", ""))
    if k not in keys:
        keys.append(k)
    return keys


def _entries(items, source_kind=None) -> list:
    out = []
    for e in items or []:
        if not isinstance(e, dict):
            continue
        try:
            s = float(e.get("elo", e.get("score")))
        except (TypeError, ValueError):
            continue
        p_usd = e.get("pareto_unit_usd")
        try:
            p_usd = float(p_usd) if p_usd is not None else None
        except (TypeError, ValueError):
            p_usd = None
        out.append({
            "id": e.get("id"),
            "match": str(e["match"]).lower() if e.get("match") else None,
            "name": e.get("name"),
            "score": s,
            "rank": e.get("rank"),
            "is_pareto": bool(e.get("is_pareto")),
            "pareto_rank": e.get("pareto_rank"),
            "pareto_sources": list(e.get("pareto_sources") or []),
            "pareto_unit_usd": p_usd,
            "cost_unit": e.get("cost_unit"),
            "source_kind": e.get("source_kind") or source_kind,
            "key": name_key(e["name"]) if e.get("name") else None,
        })
    for i, e in enumerate(sorted(out, key=lambda x: -x["score"])):
        e.setdefault("pos", i + 1)
        if not e["rank"]:
            e["rank"] = i + 1
    return out


def load_ranks(path) -> dict:
    """Leaderboard scores per board: {"boards": {board: [entries]}, "source", "date"}.
    New format: {"source", "date", "boards": {"video": {"url", "entries": [{"name", "elo", "id"?, "rank"?}]}, ...}}.
    Old format ({"entries": [{"match", "score"}]} or {match: score}) becomes one board "*" every job uses."""
    if not path:
        return {"boards": {}}
    return load_ranks_data(common.load_json(path))


def load_ranks_data(data) -> dict:
    boards = {}
    board_sources = {}
    if isinstance(data, dict) and isinstance(data.get("boards"), dict):
        for b, v in data["boards"].items():
            kind = "pareto" if (isinstance(v, dict) and v.get("category") == "pareto") else "arena"
            boards[b] = _entries(v.get("entries", []) if isinstance(v, dict) else v, source_kind=kind)
            if boards[b]:
                board_sources[b] = kind
    else:
        items = data.get("entries", data) if isinstance(data, dict) else data
        if isinstance(items, dict):
            items = [{"match": k, "score": v} for k, v in items.items() if k not in ("source", "date", "notes")]
        boards["*"] = _entries(items)
    meta = data if isinstance(data, dict) else {}
    urls = {b: (v.get("url") if isinstance(v, dict) else None) for b, v in (meta.get("boards") or {}).items()}
    published = {b: (v.get("published") if isinstance(v, dict) else None) for b, v in (meta.get("boards") or {}).items()}
    return {"boards": {k: v for k, v in boards.items() if v}, "board_sources": board_sources,
            "source": meta.get("source"),
            "date": meta.get("date") or (meta.get("fetched") or "")[:10] or None, "urls": urls, "published": published,
            "credit": meta.get("credit")}


def _arena_get(url, attempts=4):
    """One JSON answer of the dataset viewer, with retries: it answers 5xx now and then."""
    import time
    import urllib.error
    import urllib.request
    last = None
    for i in range(attempts):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "tokentide-professional-video",
                                                       "Accept": "application/json"})
            with common.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode("utf-8"))
        except (urllib.error.URLError, OSError, ValueError) as e:
            last = e
            if i + 1 < attempts:
                time.sleep(min(6, 1.5 * 2 ** i))
    raise RuntimeError(f"Arena's dataset could not be read ({last})")


def _complete(rows, category, truncated) -> bool:
    """Rows come grouped by category: a category is complete once another one follows it (or nothing is left)."""
    idx = [i for i, r in enumerate(rows) if r.get("category") == category]
    return bool(idx) and (not truncated or idx[-1] < len(rows) - 1)


def fetch_arena() -> dict:
    """The latest Arena leaderboards the skill uses, in ranks.json's format, with their source and licence.
    The first 100 rows of each subset come from the viewer's cache (dependable); a category that runs past them
    is paged with /rows, and when that fails the board falls back to its next category."""
    import urllib.parse
    base = os.environ.get("TOKENTIDE_ARENA_URL", ARENA_ROWS_URL).rstrip("/")
    out = {"source": "Arena (arena.ai) leaderboard dataset", "license": "CC BY 4.0", "dataset": ARENA_DATASET_URL,
           "fetched": common.now_iso(), "credit": ARENA_CREDIT, "boards": {}}
    errors = []
    for board, (what, config, categories) in ARENA_BOARDS.items():
        q = {"dataset": ARENA_DATASET, "config": config, "split": "latest"}
        try:
            first = _arena_get(f"{base}/first-rows?{urllib.parse.urlencode(q)}")
        except RuntimeError as e:
            errors.append(str(e))
            continue
        rows = [r.get("row") or {} for r in first.get("rows") or []]
        truncated = bool(first.get("truncated"))
        for category in categories:
            mine = [r for r in rows if r.get("category") == category]
            if not _complete(rows, category, truncated):
                if not truncated and not mine:
                    continue
                try:  # page on from the cached rows
                    offset, seen, more = len(rows), bool(mine), True
                    while more:
                        page = _arena_get(f"{base}/rows?{urllib.parse.urlencode({**q, 'offset': offset, 'length': 100})}",
                                          attempts=3)
                        batch = [r.get("row") or {} for r in page.get("rows") or []]
                        hits = [r for r in batch if r.get("category") == category]
                        mine += hits
                        seen = seen or bool(hits)
                        offset += len(batch)
                        more = bool(batch) and offset < int(page.get("num_rows_total") or 0) and \
                            not (seen and batch[-1].get("category") != category)
                except RuntimeError as e:
                    common.log(f"Arena {config}/{category}: {e}; using the next category")
                    continue
            entries = [{"name": r.get("model_name"), "score": r.get("rating"), "rank": r.get("rank"),
                        "organization": r.get("organization"), "votes": r.get("vote_count")}
                       for r in mine if r.get("model_name") and r.get("rating") is not None]
            if entries:
                dates = sorted({str(r.get("leaderboard_publish_date"))[:10] for r in mine
                                if r.get("leaderboard_publish_date")})
                out["boards"][board] = {"what": what, "subset": config, "category": category,
                                        "published": dates[-1] if dates else None, "entries": entries}
                break
    if not out["boards"]:
        raise RuntimeError("; ".join(errors[:1]) or "Arena's dataset returned no leaderboard rows")
    return out


def fetch_tokentide_pareto(lane="standard") -> dict:
    """Fetch calibrated media & audio Elo scores + Pareto frontier flags from Tokentide's authenticated
    `/v1/models/pareto` API across image, image_edit, video_i2v, video_t2v, tts, and music.
    Boards unavailable (401/404/503 or offline) are omitted so arena_ranks() can fall back cleanly."""
    cost_basis = lane if lane in ("standard", "lowtide", "list") else "standard"
    boards = {}
    dates = set()
    for board, (what, category) in PARETO_BOARDS.items():
        try:
            j = api.get(
                f"/models/pareto?category={category}&cost_basis={cost_basis}&include_dominated=true",
                retries=2,
            ).json()
        except Exception:
            continue
        if not isinstance(j, dict):
            continue
        data = j.get("data")
        if not isinstance(data, list) or not data:
            continue
        cost_unit = j.get("cost_unit")
        scored = [m for m in data if isinstance(m, dict) and m.get("quality_score") is not None]
        # Rank 1 = highest quality Elo (matching Arena #1 semantics), while preserving frontier_rank (1 = cheapest on frontier).
        scored.sort(key=lambda m: -float(m["quality_score"]))
        entries = []
        for idx, m in enumerate(scored):
            pr = m.get("pricing") if isinstance(m.get("pricing"), dict) else {}
            unit_str = (
                pr.get("lowtide_unit_usd") if cost_basis == "lowtide" and pr.get("lowtide_unit_usd")
                else pr.get("list_unit_usd") if cost_basis == "list" and pr.get("list_unit_usd")
                else pr.get("standard_unit_usd") or pr.get("list_unit_usd")
            )
            try:
                unit_usd = float(unit_str) if unit_str is not None else None
            except (TypeError, ValueError):
                unit_usd = None
            entries.append({
                "id": m.get("id"),
                "name": m.get("name") or m.get("id"),
                "score": float(m["quality_score"]),
                "rank": idx + 1,
                "is_pareto": bool(m.get("is_pareto")),
                "pareto_rank": m.get("frontier_rank"),
                "pareto_sources": list(m.get("sources") or []),
                "pareto_unit_usd": unit_usd,
                "cost_unit": cost_unit,
                "source_kind": "pareto",
                "organization": m.get("creator"),
            })
        if entries:
            snap_date = str(j.get("snapshot_date") or "")[:10] or None
            if snap_date:
                dates.add(snap_date)
            boards[board] = {"what": what, "subset": category, "category": "pareto",
                             "cost_basis": cost_basis, "cost_unit": cost_unit,
                             "published": snap_date, "entries": entries}
    if not boards:
        return {}
    return {
        "source": "Tokentide Pareto API (Artificial Analysis + Arena)",
        "lane": cost_basis,
        "fetched": common.now_iso(),
        "date": max(dates) if dates else None,
        "credit": PARETO_CREDIT,
        "boards": boards,
    }


def arena_ranks(root, refresh=False, lane=None) -> dict:
    """Live quality ratings for this project: cached in arena.json for ARENA_MAX_AGE_H hours.
    Prefers Tokentide's authenticated /v1/models/pareto API (covering image, image_edit, video, TTS
    and music from Artificial Analysis + Arena), falling back per-board to Arena's open Hugging Face
    dataset (CC BY 4.0) whenever a board isn't returned."""
    want_lane = lane or LANE or "standard"
    path = (Path(root) / "arena.json") if root else None
    cached = common.load_json(path, default=None) if path and path.is_file() else None
    if cached and not refresh:
        try:
            age = dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(cached["fetched"].replace("Z", "+00:00"))
            same_lane = (cached.get("lane") in (None, want_lane))
            if age < dt.timedelta(hours=ARENA_MAX_AGE_H) and same_lane:
                return cached
        except (KeyError, ValueError, TypeError):
            pass
    pareto = fetch_tokentide_pareto(want_lane)
    have = set((pareto.get("boards") or {}).keys())
    need_arena = any(b not in have for b in ARENA_BOARDS)
    arena = {}
    arena_err = None
    if need_arena:
        try:
            arena = fetch_arena()
        except RuntimeError as e:
            arena_err = e
    merged_boards = dict(arena.get("boards") or {})
    merged_boards.update(pareto.get("boards") or {})
    if not merged_boards:
        if cached:
            common.log(f"{arena_err}; using the Arena ratings saved on {cached.get('fetched', '?')[:10]}")
            return cached
        common.log(f"{arena_err}. Levels for video and images use the skill's own estimate this time (allow "
                   "datasets-server.huggingface.co for Arena's ratings).")
        return {}
    data = {
        "source": pareto.get("source") or arena.get("source"),
        "lane": want_lane if pareto.get("boards") else None,
        "license": arena.get("license"),
        "dataset": arena.get("dataset"),
        "fetched": common.now_iso(),
        "date": pareto.get("date") or arena.get("date"),
        "credit": PARETO_CREDIT if pareto.get("boards") else arena.get("credit", ARENA_CREDIT),
        "boards": merged_boards,
    }
    if path:
        common.save_json(path, data)
    return data


def ratings(a, root) -> dict:
    """The quality ratings to use: --ranks FILE (a hand-made ranks.json) > --ratings none > Arena (default)."""
    if getattr(a, "ranks", None):
        return load_ranks(a.ranks)
    if getattr(a, "ratings", "arena") == "none":
        return {"boards": {}}
    data = arena_ranks(root, getattr(a, "refresh_ratings", False))
    if not data:
        return {"boards": {}}
    r = load_ranks_data(data)
    r["credit"] = data.get("credit", ARENA_CREDIT)
    return r


def board_for(job, ranks):
    boards = ranks.get("boards") or {}
    b = BOARDS.get(job)
    if b in boards:
        return b
    if BOARD_FALLBACK.get(b) in boards:
        return BOARD_FALLBACK[b]
    return "*" if "*" in boards else None


def lb_entry(m, entries):
    """The leaderboard entry for a catalog model: an exact `id`, else the longest `match` substring of the id,
    else the same name (the highest score when several names fit)."""
    mid = m["id"].lower()
    exact = [e for e in entries if e.get("id") and str(e["id"]).lower() == mid]
    if exact:
        return max(exact, key=lambda e: e["score"])
    subs = [e for e in entries if e.get("match") and e["match"] in mid]
    if subs:
        return max(subs, key=lambda e: len(e["match"]))
    keys = model_keys(m)
    named = [e for e in entries if e.get("key") and not e.get("id") and not e.get("match")
             and any(same_model(e["key"], k) for k in keys)]
    return max(named, key=lambda e: e["score"]) if named else None


# ---------------------------------------------------------------- recommend
def describe(m, job):
    mid = m["id"]
    fam, ver = family_version(mid)
    d = {"id": mid, "name": display_name(m), "job": job, "family": fam, "version": ".".join(map(str, ver)) if ver else "",
         "_ver": ver, "_m": m, "tier": tier(mid), "privacy": privacy(m), "created": created(m),
         "offline": bool(spec(m).get("offline")), "deprecated": bool(spec(m).get("deprecation") or spec(m).get("deprecated")),
         "traits": [str(t).lower() for t in spec(m).get("traits") or []]}
    if JOBS[job][0] == "video":
        durs = lists(m, "duration")
        ress = lists(m, "resolution")
        cons = spec(m).get("constraints") or {}
        audio_cap = cons.get("audio") if isinstance(cons.get("audio"), bool) else bool_caps(m, "audio")
        audio_cfg = (cons.get("audio_configurable") if isinstance(cons.get("audio_configurable"), bool)
                     else bool_caps(m, "audio_configurable", "audioconfigurable"))
        end_f = bool_caps(m, "endimage", "end_image", "lastframe")
        if end_f is None and "end frame" in str(spec(m).get("description") or "").lower():
            end_f = True
        d.update(durations=durs, resolutions=ress, aspects=lists(m, "aspect"),
                 max_dur=max([num(x) for x in durs], default=None), max_res=max(ress, key=res_px) if ress else None,
                 supports_hi_res=(not ress) or any(res_px(r) >= 1080 for r in ress),
                 audio=audio_cap, audio_configurable=audio_cfg, end_frame=end_f)
        if d["audio"] is None and fam in NATIVE_AUDIO_FAMILIES:
            d["audio_guess"] = True
    elif JOBS[job][0] == "image":
        caps = common.spec_lookup(m, "maxinputimages", "max_input_images")
        mx = [v for v in caps.values() if isinstance(v, (int, float))]
        lp = image_price(m)
        mult = tt_multiplier(m, LANE)
        d.update(list_price=lp, price=round(lp * mult, 4) if (lp is not None and mult) else lp, multiplier=mult,
                 max_inputs=int(mx[0]) if mx else None, resolutions=lists(m, "resolution"))
    if JOBS[job][0] in ("video", "music") or job == "tts":
        lt = tt(m).get("lowtide") if isinstance(tt(m).get("lowtide"), dict) else {}
        d["lowtide_ok"] = bool(lt.get("eligible")) if lt else None
    if JOBS[job][0] == "music":
        ms_ = spec(m)
        d.update(
            max_dur=ms_.get("max_duration"),
            min_dur=ms_.get("min_duration"),
            force_instrumental=bool(ms_.get("supports_force_instrumental")),
            supports_loop=bool(ms_.get("supports_loop")),
            supports_lyrics=bool(ms_.get("supports_lyrics")),
            prompt_limit=ms_.get("prompt_character_limit"),
        )
    if job == "tts":
        voices = lists(m, "voice")
        p1k, l1k = tts_price_1k(m, LANE)
        d.update(voices=len(voices), sample_voices=voices[:6], queued=queued_tts(m), price=p1k, list_price=l1k)
    return d


def candidates(models, job, prune=True):
    kind = JOBS[job][0]
    out = []
    for m in models:
        mt = m.get("type")
        if kind == "image" and mt not in ("image", "inpaint"):  # edit models are type "inpaint"
            continue
        if kind == "video" and mt != "video":
            continue
        if kind == "tts" and not (mt == "tts" or queued_tts(m)):
            continue
        if kind == "music":
            if mt != "music" or audio_kind(m) != job:
                continue
            if job == "music" and spec(m).get("lyrics_required"):
                continue  # vocals-only models fail without lyrics_prompt; `match` still finds them by name
        if kind == "image":
            ik = image_kind(m)
            if (job == "keyframe" and ik != "edit") or (job == "scene" and ik != "gen"):
                continue
        if kind == "video":
            vm = video_mode(m)
            want = {"i2v": "i2v", "i2v_audio": "i2v", "r2v": "r2v", "t2v": "t2v", "upscale": "upscale"}[job]
            if vm != want:
                continue
        if m.get("id") in NOT_DEFAULT:
            continue  # never a level or an option (NOT_DEFAULT)
        d = describe(m, job)
        if d["offline"] or d["deprecated"]:
            continue
        if job == "i2v_audio" and not (d.get("audio") or d.get("audio_guess")):
            continue
        out.append(d)
    # version_rank 0 = the family's newest version; prune keeps the newest two (older generations are superseded)
    by_fam = {}
    for d in out:
        by_fam.setdefault(d["family"], set()).add(d["_ver"])
    keep = []
    for d in out:
        vers = sorted(v for v in by_fam[d["family"]] if v)
        if d["_ver"] in vers:
            d["version_rank"] = len(vers) - 1 - vers.index(d["_ver"])
        elif vers:
            d["version_rank"] = len(vers)  # unversioned v1 is older than versioned siblings (e.g. elevenlabs-music vs v2.5)
        else:
            d["version_rank"] = 0
        if not prune or not vers or (d["_ver"] and d["_ver"] in vers[-2:]):
            keep.append(d)
    return keep


def normalized(entries) -> dict:
    """Leaderboard scores scaled to 0–4 within one board (so they mix with the prior's scale)."""
    if not entries:
        return {}
    lo, hi = min(e["score"] for e in entries), max(e["score"] for e in entries)
    return {id(e): (4.0 * (e["score"] - lo) / (hi - lo) if hi > lo else 3.0) for e in entries}


def quality(d, entries, now, scale=None):
    e = lb_entry(d["_m"], entries) if entries else None
    if e:
        kind = e.get("source_kind") or "arena"
        d["rating_source"] = kind
        d["quality_source"] = f"{'pareto' if kind == 'pareto' else 'leaderboard'}:{e.get('name') or e.get('match') or e.get('id')}"
        d["lb_score"], d["lb_rank"] = e["score"], e.get("rank")
        if kind == "pareto":
            d["is_pareto"] = bool(e.get("is_pareto"))
            d["pareto_rank"] = e.get("pareto_rank")
            d["pareto_sources"] = list(e.get("pareto_sources") or [])
            if e.get("pareto_unit_usd") is not None:
                d["pareto_unit_usd"] = e["pareto_unit_usd"]
            if e.get("cost_unit"):
                d["cost_unit"] = e["cost_unit"]
        base = (scale or normalized(entries)).get(id(e), 3.0)
    else:
        d["rating_source"] = "prior"
        d["quality_source"] = "prior"
        audio = AUDIO_PRIOR.get(d["job"])
        hit = next(((k, v) for k, v in audio if k in d["id"].lower()), None) if audio else None
        base = hit[1] if hit else (DEFAULT_PRIOR if audio else FAMILY_PRIOR.get(d["family"], DEFAULT_PRIOR))
        if not (hit and re.search(r"\d", hit[0])):  # a model-specific prior is final; a family prior gets tier words
            base += {"premium": 0.5, "standard": 0.0, "fast": -0.6}[d["tier"]]
        base += {0: 0.4, 1: 0.0}.get(d.get("version_rank", 0), -0.3)
        if "highest_quality" in d["traits"] or "best" in d["traits"]:
            base += 0.3
    age = (now - d["created"]).days if d["created"] else None
    d["age_days"] = age
    d["new"] = age is not None and age <= 60
    if d["new"] and not e:
        base += 0.3
    return round(base, 2)


def standard_body(d, job, dur, res):
    body = {"model": d["id"]}
    durs = d.get("durations") or []
    body["duration"] = min(durs, key=lambda x: (abs(num(x) - dur), num(x))) if durs else f"{dur}s"
    if not str(body["duration"]).endswith("s"):
        body["duration"] = f"{int(num(body['duration']))}s"
    ress = d.get("resolutions") or []
    if ress:
        want_px = res_px(res)
        exact = [r for r in ress if res_px(r) == want_px]
        if exact:
            body["resolution"] = exact[0]
        elif want_px >= 720:
            # Stay HD (>=720p) when HD was requested: prefer highest HD <= want_px, else lowest HD, else highest SD.
            hd_le = [r for r in ress if 720 <= res_px(r) <= want_px]
            hd_all = [r for r in ress if res_px(r) >= 720]
            body["resolution"] = (max(hd_le, key=res_px) if hd_le
                                  else (min(hd_all, key=res_px) if hd_all else max(ress, key=res_px)))
        else:
            le = [r for r in ress if res_px(r) <= want_px]
            body["resolution"] = max(le, key=res_px) if le else min(ress, key=res_px)
    else:
        body["resolution"] = res
    if d.get("aspects") and "9:16" in d["aspects"]:
        body["aspect_ratio"] = "9:16"
    # Never send audio=false (or redundant audio=true) when audio_configurable is False (e.g. Kling 4.5, Muse Video 2).
    if d.get("audio_configurable") is not False:
        if job == "i2v_audio":
            body["audio"] = True
        elif d.get("audio"):
            body["audio"] = False
    return body


def quote_all(items, job, dur, res, music_s=30, sfx_s=3):
    import video  # Tokentide-aware quote helper (throttled to the 60/min quote limit)

    def q(d):
        if JOBS[job][0] == "music":
            body = {"model": d["id"]}
            sec = common.audio_duration_for(d.get("_m"), music_s if job == "music" else sfx_s)
            if sec is not None:
                body["duration_seconds"] = sec
            kind = "audio"
        else:
            body, kind = standard_body(d, job, dur, res), "video"
        try:
            r = video.quote(body, kind)
            d["price"], d["list_price"], d["multiplier"] = r.get("usd"), r.get("list_usd"), r.get("multiplier")
            d["queue_open"] = r.get("queue_open")
            q_dur = body.get("duration") or (f"{body['duration_seconds']}s" if "duration_seconds" in body else "track")
            d["quoted"] = {"duration": q_dur, "resolution": body.get("resolution", ""), "audio": body.get("audio")}
        except (api.APIError, ValueError, TypeError) as e:
            d["price"], d["quote_error"] = None, str(e)[:120]
        p = d.get("price") or d.get("list_price")  # free-use accounts are quoted $0: rank them on the list price
        if p and d.get("quoted"):
            d["usd_per_s"] = round(p / max(1.0, num(d["quoted"]["duration"])), 4)
    with ThreadPoolExecutor(max_workers=3) as ex:
        list(ex.map(q, items))


def pick_options(items, job):
    """A spread of choices across quality/price:
    Premium (best expected quality) · Alt premium (best of another family) · Balanced (quality per dollar)
    · Budget (clearly cheaper, still acceptable: drafts, hook tests, volume) · Newest (released ≤60 days) · Private."""
    if not items:
        return []
    items = sorted(items, key=lambda d: (-d["q"], d.get("usd_per_s") or d.get("price") or 1e9))
    main = items
    if job == "keyframe":  # compositing a real product into a scene needs ≥2 input images
        multi = [d for d in items if (d.get("max_inputs") or 2) >= 2]
        main = multi or items
    opts = []

    def add(label, d, why):
        for o in opts:
            if o["id"] == d["id"]:
                o["labels"].append(label)
                return
        opts.append({**d, "labels": [label], "why": why})

    top = main[0]
    add("Premium", top, "highest expected quality")
    alt = next((d for d in main[1:] if d["family"] != top["family"]), None)
    if alt and alt["q"] >= top["q"] - 0.8:
        add("Alt premium", alt, "top quality from another model family")
    priced = [d for d in main if d.get("price")]
    if priced:
        unit = lambda d: d.get("usd_per_s") or d["price"]  # per second for video, so 4 s and 5 s quotes compare
        # Prefer non-dominated Pareto-frontier models for Balanced and Budget whenever the frontier has ≥2 models.
        pareto_front = frontier(priced, unit)
        pick_pool = pareto_front if len(pareto_front) >= 2 else priced
        ok = [d for d in pick_pool if d["q"] >= top["q"] - 1.3] or pick_pool
        pmin = min(unit(d) for d in ok)
        bal = max(ok, key=lambda d: d["q"] - 0.6 * math.log2(unit(d) / pmin) if pmin else d["q"])
        bal_tag = f" (Pareto #{bal['pareto_rank']})" if bal.get("is_pareto") and bal.get("pareto_rank") else (
            " (Pareto frontier)" if len(pareto_front) >= 2 and bal in pareto_front else "")
        add("Balanced", bal, "best quality per dollar" + bal_tag)
        wide = [d for d in pick_pool if d["q"] >= top["q"] - 2.0] or pick_pool
        cheaper = [d for d in wide if unit(d) <= 0.75 * unit(bal)]
        budget = min(cheaper or wide, key=lambda d: (unit(d), -d["q"]))
        bud_tag = f" (Pareto #{budget['pareto_rank']})" if budget.get("is_pareto") and budget.get("pareto_rank") else ""
        add("Budget", budget, "cheapest acceptable — drafts, hook tests, volume" + bud_tag)
    newest = [d for d in main if d.get("new")]
    if newest:
        n = max(newest, key=lambda d: (d["created"], d["q"]))
        add("Newest", n, f"released ~{n['age_days']} days ago — worth a test take")
    priv = [d for d in items if d["privacy"] == "private"]
    if priv:
        note = "" if job != "keyframe" or (priv[0].get("max_inputs") or 2) >= 2 else " (single-image edit only)"
        add("Private", priv[0], "zero data retention — confidential / unreleased products" + note)
    return opts


def fmt_price(d, job):
    p = d.get("price")
    if p is None:
        return "?"
    lp = d.get("list_price")
    lt = " · LT" if d.get("lowtide_ok") else ""
    if job == "tts":
        return f"${p:.3f}/1k chars" + (f" (list ${lp:.3f})" if lp and abs(lp - p) > 0.0005 else "") + lt
    tail = f" (list {money(lp)})" if lp and abs(lp - p) > 0.0005 else ""
    if JOBS[job][0] in ("video", "music"):
        q = d.get("quoted") or {}
        return f"{money(p)}/{q.get('duration', '')} {q.get('resolution', '')}".strip() + tail + lt
    return f"${p:.3f}/img" + (f" (list ${lp:.3f})" if lp and abs(lp - p) > 0.0005 else "")


def per_video(d, job, shots=3, takes=2, kf_per_shot=3):
    p = d.get("price")
    if p is None:
        return None
    return round(p * shots * takes, 2) if JOBS[job][0] == "video" else round(p * shots * kf_per_shot, 2)


def privacy_warning(models) -> list:
    privs = {privacy(m) for m in models}
    edit_models = [m for m in models if m.get("type") in ("image", "inpaint") and image_kind(m) == "edit"]
    if "anonymized" not in privs or not edit_models:
        return ["> **Your key only sees Private models.** Its privacy mode is `private` (the default for keys made before "
                "2026-11-17), which hides the anonymized models: background removal, most premium image-edit and video models, and every music "
                "model. Set the key to privacy mode `all` (or `private_text`, which keeps only text models private) "
                "in the Tokentide dashboard to get the full catalog.", ""]
    return []


def cmd_recommend(a):
    global LANE
    LANE = a.lane or "standard"
    api.set_lane(a.lane)
    if a.project:
        api.use_project(a.project)
    models = catalog(a)
    ranks = ratings(a, Path(a.project) if a.project else None)
    now = dt.datetime.now(dt.timezone.utc)
    jobs = ([j.strip() for j in a.jobs.split(",")] if a.jobs else
            ["keyframe", "scene", "i2v", "i2v_audio", "r2v", "tts", "music", "sfx"])
    report = {"generated": common.now_iso(), "standard_clip": {"duration_s": a.duration, "resolution": a.resolution},
              "ranks_file": a.ranks, "jobs": {}}
    lines = [f"# Model options — live from Tokentide {now:%Y-%m-%d} ({LANE} lane)",
             f"Quality = {'Arena leaderboard ratings (video, images) + ' if ranks['boards'] else ''}the skill's estimate "
             f"(maker/family prior, tier, recency). "
             f"Prices are what Tokentide charges now (official API list price × today's tide multiplier); video/music are live quotes "
             f"for one {a.duration}s clip / 30 s track. Per-video ≈ 3 shots × 2 takes (images: 3 shots × 3 variants). "
             f"LT = eligible for the cheaper Low Tide lane. Prices fall through the UTC day (cheapest just before 00:00 UTC).", ""]
    lines += privacy_warning(models)
    if ranks.get("credit"):
        lines += [ranks["credit"], ""]
    for job in jobs:
        if job not in JOBS:
            common.log(f"unknown job '{job}' (valid: {', '.join(JOBS)})")
            continue
        items = candidates(models, job)
        entries = ranks["boards"].get(board_for(job, ranks) or "", [])
        scale = normalized(entries)
        for d in items:
            d["q"] = quality(d, entries, now, scale)
        if JOBS[job][0] in ("video", "music") and job != "upscale" and items and not a.no_quote:
            items = sorted(items, key=lambda d: -d["q"])[: a.max_quotes]
            quote_all(items, job, a.duration, a.resolution)
        opts = pick_options(items, job) if job != "tts" else sorted(items, key=lambda d: (-d["q"], d["id"]))[:4]
        report["jobs"][job] = {"label": JOBS[job][1], "options": [], "candidates": len(items)}
        lines += [f"## {job} — {JOBS[job][1]}", ""]
        if not opts:
            lines += ["_No matching models in the live catalog._", ""]
            continue
        if job == "tts":
            lines += ["| model | voices | privacy | added | price |", "|---|---|---|---|---|"]
        elif JOBS[job][0] == "music":
            lines += ["| option | model | added | privacy | price | why |", "|---|---|---|---|---|---|"]
        elif JOBS[job][0] == "video":
            lines += ["| option | model | ver | added | max dur | max res | audio | end frame | privacy | price | ≈ per video | why |",
                      "|---|---|---|---|---|---|---|---|---|---|---|---|"]
        else:
            lines += ["| option | model | ver | added | inputs | privacy | price | ≈ per video | why |",
                      "|---|---|---|---|---|---|---|---|---|"]
        for o in opts:
            added = o["created"].strftime("%Y-%m") if o.get("created") else "?"
            yn = lambda v, g=False: "yes" if v else ("likely" if g else ("no" if v is False else "?"))
            pv = per_video(o, job)
            if job == "tts":
                lines.append(f"| `{o['id']}` | {o.get('voices', '?')} | {o['privacy']} | {added} | {fmt_price(o, job)} |")
            elif JOBS[job][0] == "music":
                lines.append(f"| {'/'.join(o['labels'])}{' 🆕' if o.get('new') else ''} | `{o['id']}` | {added} | "
                             f"{o['privacy']} | {fmt_price(o, job)} | {o['why']} |")
            elif JOBS[job][0] == "video":
                lines.append(f"| {'/'.join(o['labels'])}{' 🆕' if o.get('new') else ''} | `{o['id']}` | {o['version'] or '-'} | {added} | "
                             f"{(str(int(o['max_dur'])) + 's') if o.get('max_dur') else '?'} | {o.get('max_res') or '?'} | "
                             f"{yn(o.get('audio'), o.get('audio_guess'))} | {yn(o.get('end_frame'))} | {o['privacy']} | "
                             f"{fmt_price(o, job)} | {('$' + format(pv, '.2f')) if pv is not None else '?'} | {o['why']} |")
            else:
                lines.append(f"| {'/'.join(o['labels'])}{' 🆕' if o.get('new') else ''} | `{o['id']}` | {o['version'] or '-'} | {added} | "
                             f"{o.get('max_inputs') or '?'} | {o['privacy']} | {fmt_price(o, job)} | "
                             f"{('$' + format(pv, '.2f')) if pv is not None else '?'} | {o['why']} |")
            report["jobs"][job]["options"].append(jsonable(o))
        lines.append("")
    lines += ["Pick per job, then: `models.py choose --project <P> i2v=<id> keyframe=<id> scene=<id> tts=<id> music=<id> sfx=<id>`",
              "Prices: video/music = live Tokentide quotes; images = official API list price × current multiplier (2K when tiered). "
              "Quality is an estimate — a test take on the shortlisted models is the real judge."]
    text = "\n".join(lines) + "\n"
    out_dir = Path(a.project) if a.project else Path(".")
    md = out_dir / "model_options.md"
    md.write_text(text, encoding="utf-8")
    common.save_json(out_dir / "model_options.json", report)
    print(text)
    print(f"saved {md} and model_options.json")


def jsonable(d) -> dict:
    return {k: (v.isoformat() if isinstance(v, dt.datetime) else v) for k, v in d.items() if not k.startswith("_")}


# ---------------------------------------------------------------- prices for a plan
class Pricer:
    """Tokentide prices for single jobs, each priced once: live quotes for video and queued audio (free),
    catalog price × the live multiplier for images and voices. Every price says how it was obtained:
    "quote" (a live Tokentide quote), "price" (Tokentide's catalog price right now) or "estimate"."""

    def __init__(self, models: dict, lane: str, fallback: dict | None = None):
        self.models, self.lane, self.cache, self.fallback = models, lane, {}, fallback or {}

    def _quote(self, body, kind):
        import video
        k = json.dumps([kind, body], sort_keys=True)
        if k not in self.cache:
            try:
                r = video.quote(body, kind)
                self.cache[k] = (r.get("usd"), r.get("list_usd"), "quote", "")
            except (api.APIError, ValueError, TypeError) as e:
                self.cache[k] = (None, None, "error", str(e).splitlines()[0][:160])
        return self.cache[k]

    def _fb(self, mid, unit, err):
        """An earlier price for this model (model_tiers.json / model_options.json), marked as an estimate."""
        fb = self.fallback.get(mid)
        if fb is not None:
            return fb * unit, None, "estimate", f"no live price ({err}); used an earlier price"
        return None, None, "missing", err or "no price"

    def video(self, mid, seconds, res, audio):
        m = self.models.get(mid)
        if not m:
            return None, None, "missing", f"{mid} is not in the catalog"
        d = describe(m, "i2v_audio" if audio else "i2v")
        body = standard_body(d, "i2v_audio" if audio else "i2v", seconds, res)
        usd, lst, basis, note = self._quote(body, "video")
        if usd is None:
            return self._fb(mid, num(body["duration"]), note)
        return usd, lst, basis, f"{body['duration']} {body.get('resolution', '')}{' with sound' if audio else ''}".strip()

    def audio(self, mid, seconds=None, chars=None):
        body = {"model": mid}
        if seconds:
            sec = common.audio_duration_for(self.models.get(mid), seconds)
            if sec is not None:
                body["duration_seconds"] = sec
        if chars:
            body["character_count"] = int(chars)
        usd, lst, basis, note = self._quote(body, "audio")
        if usd is None:
            return self._fb(mid, seconds or (chars or 0) / 1000, note)
        return usd, lst, basis, note

    def image(self, mid, inputs=1):
        m = self.models.get(mid)
        if not m:
            return None, None, "missing", f"{mid} is not in the catalog"
        lp, mult = image_price(m), tt_multiplier(m, self.lane)
        if lp is None:
            return self._fb(mid, 1, "the catalog lists no image price")
        extra, included = extra_input_price(m)
        lp += extra * max(0, inputs - included)
        if not mult:
            return lp, lp, "estimate", "no live multiplier; official API list price"
        return round(lp * mult, 6), lp, "price", ""

    def flat(self, list_usd, ref_model):
        """A fixed-price route the catalog doesn't list (background removal): its list price × the live image
        multiplier (the same for every image model)."""
        mult = tt_multiplier(self.models.get(ref_model) or {}, self.lane) if ref_model else None
        if not mult:
            return list_usd, list_usd, "estimate", "list price; no live multiplier"
        return round(list_usd * mult, 6), list_usd, "price", "flat list price"

    def tts(self, mid, chars):
        m = self.models.get(mid)
        if not m:
            return None, None, "missing", f"{mid} is not in the catalog"
        if queued_tts(m):
            usd, lst, basis, note = self.audio(mid, chars=chars)
            if usd is not None:
                return usd, lst, basis, note
        p1k, l1k = tts_price_1k(m, self.lane)
        if p1k is None:
            return self._fb(mid, chars / 1000, "the catalog lists no voice price")
        return round(p1k * chars / 1000, 6), (l1k * chars / 1000 if l1k else None), "price", ""


def plan_from(a) -> dict:
    return {k: (getattr(a, k) if getattr(a, k, None) is not None else v) for k, v in PLAN.items()}


def plan_lines(picks: dict, plan: dict, pricer: Pricer) -> list:
    """One line per kind of job in the planned batch: what, model, how many, unit price, subtotal, basis."""
    n = plan["videos"]
    rows = []

    def row(label, job, count, priced, unit_label, model=None):
        usd, lst, basis, note = priced
        rows.append({"what": label, "job": job, "model": model or picks.get(job), "count": count, "unit": unit_label,
                     "unit_usd": usd, "list_usd": lst, "basis": basis, "note": note,
                     "usd": round(usd * count, 4) if usd is not None else None,
                     "list_total": round(lst * count, 4) if lst is not None else None})

    silent = max(0, plan["shots"] - plan["audio_shots"]) if picks.get("i2v_audio") else plan["shots"]
    if picks.get("i2v") and silent:
        row("Video clips", "i2v", n * silent * plan["takes"],
            pricer.video(picks["i2v"], plan["clip_seconds"], plan["resolution"], False), "clip")
    if picks.get("i2v_audio") and plan["audio_shots"]:
        row("Video clips with sound", "i2v_audio", n * min(plan["audio_shots"], plan["shots"]) * plan["takes"],
            pricer.video(picks["i2v_audio"], plan["clip_seconds"], plan["resolution"], True), "clip")
    if picks.get("keyframe"):
        row("Product images", "keyframe", n * plan["shots"] * plan["keyframes"], pricer.image(picks["keyframe"], 2), "image")
    if picks.get("scene") and plan["scenes"]:
        row("Background images", "scene", n * plan["scenes"], pricer.image(picks["scene"]), "image")
    if picks.get("tts") and plan["vo_chars"]:
        row("Voice-over", "tts", n, pricer.tts(picks["tts"], plan["vo_chars"]), f"{plan['vo_chars']} characters")
    if picks.get("music") and plan["music_seconds"]:
        mid = picks["music"]
        m_entry = pricer.models.get(mid)
        flat_track = common.audio_duration_for(m_entry, plan["music_seconds"]) is None
        cues = int(plan.get("music_cues") or 0)
        if cues <= 0:
            cues = math.ceil(plan["music_seconds"] / 165) if (flat_track and plan["music_seconds"] > 180) else 1
        cue_sec = max(15, int(round(plan["music_seconds"] / cues))) if cues > 1 else plan["music_seconds"]
        unit_lbl = (f"cue (×{cues}/video, ~{cue_sec} s)" if cues > 1
                    else ("track (up to ~180 s)" if flat_track else f"{plan['music_seconds']} s track"))
        row("Music", "music", n * cues, pricer.audio(mid, seconds=cue_sec), unit_lbl)
    if picks.get("sfx") and plan["sfx"]:
        row("Sound effects", "sfx", n * plan["sfx"], pricer.audio(picks["sfx"], seconds=plan["sfx_seconds"]),
            f"{plan['sfx_seconds']} s effect")
    if plan["cutouts"]:
        bg = picks.get("bg_remove")
        priced = pricer.image(bg) if bg else pricer.flat(BG_REMOVE_LIST_USD, picks.get("keyframe") or picks.get("scene"))
        row("Product cut-outs (once)", "bg_remove", plan["cutouts"], priced, "image", bg or "bria-bg-remover")
    return rows


def summarize(rows, plan, models, lane) -> dict:
    priced = [r for r in rows if r["usd"] is not None]
    total = round(sum(r["usd"] for r in priced), 2)
    missing = [r for r in rows if r["usd"] is None]
    estimated = [r for r in rows if r["basis"] == "estimate"]
    label = "quote" if rows and not missing and not estimated else "estimate"
    lt = None  # Low Tide: list price × each model's Low Tide multiplier, when every line has a list price
    if lane != "lowtide" and rows and all(r["list_total"] is not None for r in rows):
        s, any_lt = 0.0, False
        for r in rows:
            m = models.get(r["model"]) or {}
            low = tt(m).get("lowtide") if isinstance(tt(m).get("lowtide"), dict) else {}
            mult = tt_multiplier(m, "lowtide") if low.get("eligible") and low.get("open") is not False else None
            any_lt |= bool(mult)
            s += r["list_total"] * (mult or (r["usd"] / r["list_total"] if r["list_total"] else 1.0))
        lt = round(s, 2) if any_lt and s < total - 0.005 else None
    return {"label": label, "total_usd": total, "per_video_usd": round(total / max(1, plan["videos"]), 2),
            "lowtide_usd": lt, "missing": [r["what"] for r in missing],
            "estimated": [r["what"] for r in estimated]}


def money(x) -> str:
    return "?" if x is None else (f"${x:.2f}" if x >= 0.995 else f"${x:.3f}" if x >= 0.01 else f"${x:.4f}")


def fallback_prices(root) -> dict:
    """Unit prices seen earlier in this project (per clip second, per image, per 1k chars...), for estimates."""
    out = {}
    if not root:
        return out
    for name in ("model_tiers.json", "model_options.json"):
        data = common.load_json(Path(root) / name, default={}) or {}
        for job, j in (data.get("jobs") or {}).items():
            for o in (j.get("options") or j.get("rated") or []):
                if o.get("usd_per_s"):
                    out.setdefault(o["id"], o["usd_per_s"])
                elif o.get("price") is not None and JOBS.get(job, ("",))[0] in ("image",):
                    out.setdefault(o["id"], o["price"])
    return out


def bg_remove_model(models: dict):
    bg = [m for m in models.values() if m.get("type") in ("image", "inpaint") and image_kind(m) == "bg"
          and not spec(m).get("offline")]
    return max(bg, key=lambda m: (created(m) or dt.datetime.min.replace(tzinfo=dt.timezone.utc)))["id"] if bg else None


# ---------------------------------------------------------------- tiers (recommendation)
def frontier(items, unit):
    """The price/quality frontier: models no other model beats on both price and quality, cheapest first."""
    out, best = [], -math.inf
    for d in sorted(items, key=lambda d: (unit(d), -d["q"])):
        if d["q"] > best:
            out.append(d)
            best = d["q"]
    return out


def pick_levels(front, unit) -> dict:
    """Essential / Pro / Max on the frontier. Its price range is split in three equal steps on a log scale:
    Essential = best rated in the cheapest third, Pro = best rated up to the second third, Max = best rated.
    With three or more frontier models the three levels are always three different models."""
    n = len(front)
    if not n:
        return {}
    top = front[-1]
    if n == 1:
        return {"essential": top, "pro": top, "max": top}
    if n == 2:
        return {"essential": front[0], "pro": top, "max": top}
    lo, hi = unit(front[0]), unit(top)
    r = (hi / lo) if lo else 1.0
    e1, e2 = lo * r ** (1 / 3) * 1.0001, lo * r ** (2 / 3) * 1.0001
    ie = max([i for i in range(n - 2) if unit(front[i]) <= e1] or [0])
    ip = max([i for i in range(ie + 1, n - 1) if unit(front[i]) <= e2] or [ie + 1])
    return {"essential": front[ie], "pro": front[ip], "max": top}


def recent(items, n):
    old = dt.datetime.min.replace(tzinfo=dt.timezone.utc)
    return sorted(items, key=lambda d: (d["created"] or old, d["id"]), reverse=True)[:n]


def unit_of(d, job):
    if JOBS[job][0] == "video":
        if d.get("usd_per_s"):
            return d.get("usd_per_s")
        if d.get("pareto_unit_usd") and d.get("cost_unit") == "usd_per_5s_video":
            return round(d["pareto_unit_usd"] / 5.0, 4)
        return None
    return d.get("price") or d.get("list_price")  # $0 on free-use accounts: rank on the list price


def tier_job(models, job, ranks, now, a, pricer) -> dict:
    """Levels for one job: the a.recent most recent models plus any Tokentide Pareto-frontier models,
    their calibrated quality scores (Tokentide Pareto API -> Arena HF -> prior), and Tokentide prices.
    For video (i2v), Essential/Pro rank on the HD (>=720p) frontier and Max requires >=1080p capability."""
    all_cands = candidates(models, job, prune=False)
    if job == "keyframe":  # compositing a real product into a scene needs ≥2 input images
        all_cands = [d for d in all_cands if (d.get("max_inputs") or 2) >= 2] or all_cands
    board_name = board_for(job, ranks)
    entries = ranks["boards"].get(board_name or "", [])
    pareto_ids = {str(e["id"]).lower() for e in entries if e.get("is_pareto") and e.get("id")}
    items = recent(all_cands, a.recent)
    seen_ids = {d["id"] for d in items}
    for d in all_cands:
        if d["id"] not in seen_ids and d["id"].lower() in pareto_ids:
            items.append(d)
            seen_ids.add(d["id"])
    scale = normalized(entries)
    for d in items:
        d["q"] = quality(d, entries, now, scale)
    rated = [d for d in items if d["quality_source"] != "prior"]
    basis = "leaderboard" if rated else "estimated"
    rating_source = (
        "pareto" if any(d.get("rating_source") == "pareto" for d in rated)
        else ("arena" if rated else "estimated")
    )
    pool = rated or items
    hd_res = a.resolution or ("720p" if job == "i2v" else PLAN["resolution"])
    if JOBS[job][0] in ("video", "music") and pool and not a.no_quote:
        # Quote Tokentide Pareto-frontier models first so they always get exact live quotes for the plan.
        pool = sorted(pool, key=lambda d: (0 if d.get("is_pareto") else 1, -d["q"]))[: a.max_quotes]
        quote_all(pool, job, a.clip_seconds or PLAN["clip_seconds"], hd_res,
                  music_s=a.music_seconds or PLAN["music_seconds"], sfx_s=a.sfx_seconds or PLAN["sfx_seconds"])
    priced = [d for d in pool if unit_of(d, job)]
    front = frontier(priced, lambda d: unit_of(d, job))
    levels = pick_levels(front, lambda d: unit_of(d, job))

    # Max video MUST support >= 1080p (quoted at >= 1080p so Max is always the flagship HD/4K Pareto leader).
    if job == "i2v" and priced:
        max_res = a.resolution if (a.resolution and res_px(a.resolution) >= 1080) else "1080p"
        hi_base = [dict(d) for d in priced if d.get("supports_hi_res", True)]
        if hi_base:
            if not a.no_quote:
                # Re-quote only candidates whose previous quote wasn't already at >= 1080p.
                need_q = [d for d in hi_base if res_px((d.get("quoted") or {}).get("resolution", "")) < res_px(max_res)]
                if need_q:
                    quote_all(need_q, job, a.clip_seconds or PLAN["clip_seconds"], max_res)
            hi_priced = [d for d in hi_base if unit_of(d, job)]
            hi_front = frontier(hi_priced, lambda d: unit_of(d, job))
            if hi_front:
                levels["max"] = hi_front[-1]

    unrated = [d for d in items if d["quality_source"] == "prior" and basis == "leaderboard"]
    old = dt.datetime.min.replace(tzinfo=dt.timezone.utc)
    fresh = [d for d in unrated if d.get("age_days") is not None and d["age_days"] <= NEW_UNRATED_MAX_DAYS]
    fresh.sort(key=lambda d: (-(d["created"] or old).timestamp(), -d["q"]))
    fresh = fresh[:4]
    if fresh and JOBS[job][0] in ("video", "music") and not a.no_quote:
        quote_all(fresh, job, a.clip_seconds or PLAN["clip_seconds"], hd_res,
                  music_s=a.music_seconds or PLAN["music_seconds"], sfx_s=a.sfx_seconds or PLAN["sfx_seconds"])

    return {"job": job, "board": board_name, "basis": basis, "rating_source": rating_source,
            "recent": len(items), "rated": rated, "unrated": unrated, "new_unrated": fresh, "priced": priced,
            "frontier": front, "levels": levels, "unpriced": [d for d in pool if not unit_of(d, job)]}


def audio_pick(i2v_res, level, models):
    """The model for shots that need real sound: the level's video model when it makes sound, else the best
    rated video model with sound that costs no more."""
    pick = i2v_res["levels"].get(level)
    if not pick:
        return None
    if pick.get("audio") or pick.get("audio_guess"):
        return pick["id"]
    unit = lambda d: d.get("usd_per_s") or math.inf
    sound = [d for d in i2v_res["priced"] if d.get("audio") or d.get("audio_guess")]
    cheaper = [d for d in sound if unit(d) <= unit(pick)]
    if cheaper:
        return max(cheaper, key=lambda d: d["q"])["id"]
    return min(sound, key=unit)["id"] if sound else None


def r2v_pick(models_list, models_map, i2v_id, level, ranks, now, hi_res_only=False):
    """Derive @r2v for a tier: direct -reference-to-video sibling of @i2v when callable,
    else top Pareto/Arena-rated r2v model matching the tier's quality and resolution band."""
    if i2v_id:
        for a_pat, b_pat in (("image-to-video", "reference-to-video"), ("-i2v", "-r2v")):
            if a_pat in i2v_id:
                sib = i2v_id.replace(a_pat, b_pat)
                m = models_map.get(sib)
                if m and not spec(m).get("offline") and not (spec(m).get("deprecation") or spec(m).get("deprecated")):
                    if not hi_res_only or describe(m, "r2v").get("supports_hi_res", True):
                        return sib
    cands = candidates(models_list, "r2v", prune=False)
    if hi_res_only:
        cands = [d for d in cands if d.get("supports_hi_res", True)] or cands
    if not cands:
        return None
    entries = ranks["boards"].get(board_for("i2v", ranks) or "", [])
    scale = normalized(entries)
    for d in cands:
        d["q"] = quality(d, entries, now, scale)
    old = dt.datetime.min.replace(tzinfo=dt.timezone.utc)
    ordered = sorted(cands, key=lambda d: (-d["q"], -(d["created"] or old).timestamp()))
    if level == "essential" and len(ordered) >= 3:
        return ordered[min(2, len(ordered) - 1)]["id"]
    return ordered[0]["id"]


def sfx_pick(models, music_id=None, n_recent=30, now=None):
    """Best quality-ranked SFX model (AUDIO_PRIOR + recency) as a fallback when no tier pick exists."""
    items = recent(candidates(models, "sfx", prune=False), n_recent)
    if not items:
        return None
    now = now or dt.datetime.now(dt.timezone.utc)
    for d in items:
        d["q"] = quality(d, [], now)
    old = dt.datetime.min.replace(tzinfo=dt.timezone.utc)
    return max(items, key=lambda d: (d["q"], d.get("created") or old))["id"]


def level_cell(d, job) -> str:
    if not d:
        return "—"
    u = unit_of(d, job)
    if JOBS[job][0] == "video":
        price = f"{money(u)}/s"
    elif job == "tts":
        price = f"{money(u)}/1k chars"
    elif JOBS[job][0] == "music":
        price = f"{money(d.get('price'))}/{(d.get('quoted') or {}).get('duration', 'track')}"
    else:
        price = f"{money(u)}/image"
    if d.get("rating_source") == "pareto":
        elo = f"Elo {int(round(d['lb_score']))}" if d.get("lb_score") else ""
        if d.get("is_pareto") and d.get("pareto_rank"):
            rank = f" · Pareto #{d['pareto_rank']}" + (f" ({elo})" if elo else "")
        elif elo:
            rank = f" · {elo}"
        else:
            rank = ""
    else:
        rank = f" · Arena #{d['lb_rank']}" if d.get("lb_rank") else (" · estimate" if d.get("quality_source") == "prior" else "")
    return f"{d['name']} (`{d['id']}`){rank} · {price}"


def sota_max_video_options(models_list, i2v_res, pricer, plan, now, max_options=6) -> list:
    """Dynamically curated high-resolution (>=1080p / 4K) SOTA i2v video options for the flagship Max tier,
    led by the live Pareto Max winner, followed by top Pareto/Arena models across families plus any brand-new
    high-res releases (<30d old) awaiting benchmarks."""
    by_id = {d["id"]: dict(d) for d in (i2v_res.get("priced") or []) + (i2v_res.get("rated") or []) + (i2v_res.get("new_unrated") or [])}
    all_i2v = recent(candidates(models_list, "i2v", prune=False), 40)
    hi_res = []
    for d in all_i2v:
        if not d.get("supports_hi_res", True):
            continue
        cur = by_id.get(d["id"]) or dict(d)
        cur.setdefault("resolutions", d.get("resolutions") or [])
        cur.setdefault("durations", d.get("durations") or [])
        cur.setdefault("audio", d.get("audio"))
        cur.setdefault("audio_configurable", d.get("audio_configurable"))
        cur.setdefault("audio_guess", d.get("audio_guess"))
        cur.setdefault("end_frame", d.get("end_frame"))
        cur.setdefault("age_days", d.get("age_days"))
        hi_res.append(cur)
    max_pick = i2v_res.get("levels", {}).get("max")
    max_def = max_pick["id"] if max_pick else None

    def _rank_key(d):
        is_def = 0 if (max_def and d["id"] == max_def) else 1
        has_lb = 0 if d.get("lb_score") else 1
        lb = -(d.get("lb_score") or 0.0)
        is_par = 0 if d.get("is_pareto") else 1
        fam_p = -(FAMILY_PRIOR.get(d.get("family", ""), DEFAULT_PRIOR)
                  + (0.4 if d.get("tier") == "premium" else -0.4 if d.get("tier") == "fast" else 0.0))
        ts = -(d["created"].timestamp() if d.get("created") else 0.0)
        return (is_def, has_lb, lb, is_par, fam_p, ts)

    ranked = sorted(hi_res, key=_rank_key)
    picked, seen_fams, seen_ids = [], set(), set()

    def _add_opt(d, new_unrated=False):
        want_audio = bool(d.get("audio") or d.get("audio_guess"))
        usd, lst, basis, note = pricer.video(d["id"], plan["clip_seconds"], "1080p", want_audio)
        res_4k = next((r for r in (d.get("resolutions") or []) if res_px(r) >= 2160), None)
        hi_labels = [r for r in (d.get("resolutions") or []) if res_px(r) >= 1080] or ["1080p"]
        picked.append({
            "id": d["id"],
            "name": d["name"],
            "default": bool(max_def and d["id"] == max_def),
            "arena_rank": d.get("lb_rank"),
            "is_pareto": bool(d.get("is_pareto")),
            "pareto_rank": d.get("pareto_rank"),
            "quality_elo": d.get("lb_score"),
            "new_unrated": new_unrated,
            "age_days": d.get("age_days"),
            "resolutions": hi_labels,
            "supports_4k": bool(res_4k),
            "audio": want_audio,
            "end_frame": bool(d.get("end_frame")),
            "clip_usd": usd,
            "list_usd": lst,
            "usd_per_s": round(usd / max(1, plan["clip_seconds"]), 4) if usd is not None else None,
            "basis": basis,
            "note": note,
        })
        seen_ids.add(d["id"])

    # Pick top benchmarked high-res models across families first (reserving up to 1 slot for brand-new unrated releases).
    fresh_hi = [d for d in (i2v_res.get("new_unrated") or []) if d.get("supports_hi_res", True)]
    rated_cap = max(1, max_options - (1 if fresh_hi else 0))
    for d in ranked:
        fam = d.get("family") or d["id"]
        if d["id"] != max_def and fam in seen_fams:
            continue
        seen_fams.add(fam)
        _add_opt(d, new_unrated=not bool(d.get("lb_score")))
        if len(picked) >= rated_cap:
            break
    for d in fresh_hi:
        if d["id"] not in seen_ids and len(picked) < max_options:
            _add_opt(d, new_unrated=True)
    return picked


def _music_best_for(d) -> str:
    mid = d["id"].lower()
    if "lyria" in mid:
        return "richest score up to ~3 min/cue; chain per-act for longer (prompt 'no vocals' + verify)"
    if "elevenlabs" in mid:
        return "exact 3–600 s single track + native instrumental lock"
    if "minimax" in mid:
        return "structured songs (vocals/lyrics or native instrumental)"
    if "sonilo" in mid:
        return "commercial-use-safe, exact 1–600 s duration"
    if "ace-step" in mid:
        return "ultra-budget drafts (60–210 s buckets)"
    if "stable-audio" in mid:
        return "ambient textures & short cues (5–190 s)"
    return "general original score"


def _sfx_best_for(d) -> str:
    mid = d["id"].lower()
    if "elevenlabs" in mid:
        return "SOTA foley, impacts & native looping ambience (1–22 s, ≤450-char prompt)"
    if "sonilo" in mid:
        return "long single-pass ambient beds (up to 180 s) & commercial-use-safe SFX"
    if "mmaudio" in mid:
        return "low-cost SFX drafts (1–30 s)"
    return "general sound effects"


def sota_audio_options(models_list, job, job_res, pricer, plan, now, ranks=None, max_options=5) -> list:
    """Dynamically curated SOTA music or SFX options across families (live Max Pareto pick first, then Elo / prior)."""
    by_id = {d["id"]: dict(d) for d in (job_res.get("priced") or []) + (job_res.get("rated") or [])}
    entries = (ranks or {}).get("boards", {}).get(board_for(job, ranks or {}) or "", [])
    scale = normalized(entries)
    all_items = recent(candidates(models_list, job, prune=False), 30)
    for d in all_items:
        d["q"] = quality(d, entries, now, scale)
    max_pick = (job_res.get("levels") or {}).get("max")
    max_def = max_pick["id"] if max_pick else None
    old = dt.datetime.min.replace(tzinfo=dt.timezone.utc)
    ranked = sorted(
        all_items,
        key=lambda d: (
            0 if (max_def and d["id"] == max_def) else 1,
            0 if d.get("lb_score") else 1,
            -(d.get("lb_score") or 0.0),
            -d["q"],
            -(d["created"] or old).timestamp(),
        ),
    )
    picked, seen_fams = [], set()
    sec_want = plan["music_seconds"] if job == "music" else plan["sfx_seconds"]
    for d in ranked:
        fam = d.get("family") or d["id"]
        if d["id"] != max_def and fam in seen_fams:
            continue
        seen_fams.add(fam)
        cur = by_id.get(d["id"]) or d
        usd, lst, basis, note = pricer.audio(d["id"], seconds=sec_want)
        dur_used = common.audio_duration_for(d.get("_m"), sec_want)
        max_dur = d.get("max_dur")
        entry = {
            "id": d["id"],
            "name": d["name"],
            "default": bool(max_def and d["id"] == max_def),
            "is_pareto": bool(d.get("is_pareto") or cur.get("is_pareto")),
            "pareto_rank": d.get("pareto_rank") or cur.get("pareto_rank"),
            "quality_elo": d.get("lb_score") or cur.get("lb_score"),
            "max_duration": max_dur,
            "quoted_unit": f"{dur_used}s" if dur_used is not None else "track",
            "price_usd": usd,
            "list_usd": lst,
            "basis": basis,
            "best_for": _music_best_for(d) if job == "music" else _sfx_best_for(d),
        }
        if job == "music":
            entry["force_instrumental"] = bool(d.get("force_instrumental"))
            entry["supports_lyrics"] = bool(d.get("supports_lyrics"))
        else:
            entry["supports_loop"] = bool(d.get("supports_loop"))
            entry["prompt_limit"] = d.get("prompt_limit")
        picked.append(entry)
        if len(picked) >= max_options:
            break
    return picked


def _new_release_rows(res: dict) -> list:
    """Flat list of newly released (<30d) unbenchmarked models across jobs with live prices."""
    rows = []
    for job in TIER_JOBS:
        for d in res[job].get("new_unrated") or []:
            u = unit_of(d, job)
            rows.append({
                "job": job,
                "id": d["id"],
                "name": d["name"],
                "age_days": d.get("age_days"),
                "created": d["created"].strftime("%Y-%m-%d") if d.get("created") else None,
                "resolutions": d.get("resolutions") or [],
                "unit_usd": u,
                "price_label": fmt_price(d, job),
                "privacy": d.get("privacy"),
            })
    return rows


def cmd_tiers(a):
    global LANE
    LANE = a.lane or "standard"
    api.set_lane(a.lane)
    root = Path(a.project) if a.project else None
    if root:
        api.use_project(root)
    models_list = catalog(a)
    models = {m["id"]: m for m in models_list}
    ranks = ratings(a, root)
    now = dt.datetime.now(dt.timezone.utc)
    plan = plan_from(a)
    pricer = Pricer(models, LANE, fallback_prices(root))
    res = {job: tier_job(models_list, job, ranks, now, a, pricer) for job in TIER_JOBS}
    bg = bg_remove_model(models)
    sota_max = sota_max_video_options(models_list, res["i2v"], pricer, plan, now)
    sota_music = sota_audio_options(models_list, "music", res["music"], pricer, plan, now, ranks=ranks)
    sota_sfx = sota_audio_options(models_list, "sfx", res["sfx"], pricer, plan, now, ranks=ranks)
    new_releases = _new_release_rows(res)
    report = {"generated": common.now_iso(), "lane": LANE, "plan": plan, "recent": a.recent,
              "source": {"name": ranks.get("source"), "date": ranks.get("date"), "credit": ranks.get("credit"),
                         "published": ranks.get("published") or {}, "board_sources": ranks.get("board_sources") or {}},
              "jobs": {}, "tiers": {}, "new_releases": new_releases, "max_sota_video": sota_max,
              "max_sota_music": sota_music, "max_sota_sfx": sota_sfx}
    for job, r in res.items():
        report["jobs"][job] = {"board": r["board"], "basis": r["basis"], "rating_source": r["rating_source"],
                               "recent": r["recent"],
                               "rated": [jsonable(d) for d in r["rated"]],
                               "frontier": [d["id"] for d in r["frontier"]],
                               "levels": {lv: (d["id"] if d else None) for lv, d in r["levels"].items()},
                               "new_unrated": [jsonable(d) for d in r.get("new_unrated") or []],
                               "not_rated": [d["id"] for d in r["unrated"]],
                               "unpriced": {d["id"]: d.get("quote_error", "no price") for d in r["unpriced"]}}
    for lv in LEVELS:
        # 100% live Pareto frontier picks across every modality (no hardcoded model pins).
        picks = {job: (r["levels"].get(lv) or {}).get("id") for job, r in res.items()}
        want_res = a.resolution or TIER_RESOLUTION.get(lv, plan["resolution"])
        i2v_id = picks.get("i2v")
        if i2v_id and i2v_id in models:
            snapped = standard_body(describe(models[i2v_id], "i2v"), "i2v", plan["clip_seconds"], want_res)
            tier_res = snapped.get("resolution") or want_res
        else:
            tier_res = want_res
        tier_plan = {**plan, "resolution": tier_res}
        picks["i2v_audio"] = audio_pick(res["i2v"], lv, models)
        r2v_id = r2v_pick(models_list, models, i2v_id, lv, ranks, now, hi_res_only=(lv == "max"))
        if r2v_id:
            picks["r2v"] = r2v_id
        if not picks.get("sfx"):
            picks["sfx"] = sfx_pick(models_list, picks.get("music"), a.recent, now=now)
        if bg:
            picks["bg_remove"] = bg
        rows = plan_lines(picks, tier_plan, pricer)
        tier_entry = {"name": LEVEL_NAMES[lv], "video_resolution": tier_res,
                      "models": {k: v for k, v in picks.items() if v and k != "bg_remove"},
                      "names": {k: display_name(models[v]) for k, v in picks.items() if v and v in models},
                      "lines": rows, **summarize(rows, tier_plan, models, LANE)}
        if lv == "max":
            tier_entry["sota_video_options"] = sota_max
            tier_entry["sota_music_options"] = sota_music
            tier_entry["sota_sfx_options"] = sota_sfx
        report["tiers"][lv] = tier_entry
    # Recommended default stack is an exact alias of the live Pareto Pro tier.
    report["default"] = {**report["tiers"]["pro"], "name": "Pro (Recommended default)"}
    # ---- the report the agent reads (and adapts for the user, in the user's language)
    src = report["source"]
    L = [f"# Model levels — live from Tokentide {now:%Y-%m-%d} ({LANE} lane)", ""]
    d_info = report["default"]
    L += [
        "## Recommended default: Pro (live Pareto sweet spot — propose first unless the user specifies other models)",
        f"- **Video:** {d_info['names'].get('i2v', '—')} (`{d_info['models'].get('i2v', '—')}`, {d_info.get('video_resolution', '720p')} clips → 1080p master)",
        f"- **Voice-over:** {d_info['names'].get('tts', '—')} (`{d_info['models'].get('tts', '—')}`)",
        f"- **Images (compositing):** {d_info['names'].get('keyframe', '—')} (`{d_info['models'].get('keyframe', '—')}`)",
        f"- **Images (scenes):** {d_info['names'].get('scene', '—')} (`{d_info['models'].get('scene', '—')}`)",
        f"- **Music:** {d_info['names'].get('music', '—')} (`{d_info['models'].get('music', '—')}`)",
        f"- **Sound effects:** {d_info['names'].get('sfx', '—')} (`{d_info['models'].get('sfx', '—')}`)",
        f"- **Total ({plan['videos']} videos):** **{money(d_info['total_usd'])}** ({d_info['label']}, ≈ {money(d_info['per_video_usd'])}/video)"
        + (f" · Low Tide ≈ {money(d_info['lowtide_usd'])}" if d_info.get("lowtide_usd") else ""),
        "Choose with: `models.py choose --project <P> --tier pro` (`--tier default` is an alias)",
        "",
    ]
    if ranks["boards"]:
        L.append(f"{ranks.get('credit') or src['name']} Read on {src['date'] or '?'}"
                 + (" (leaderboards published " + ", ".join(sorted({v for v in src['published'].values() if v})) + ")"
                    if src["published"] else "") + ". Show this credit whenever you show the ratings.")
    else:
        L.append("> **No leaderboard ratings this time** (Arena's dataset couldn't be read, or `--ratings none`): every "
                 "level uses the skill's own estimate. Say so to the user (\"estimated, without independent ratings\").")
    L += [f"Candidates: the {a.recent} most recent models per job plus all Tokentide Pareto-frontier models. Prices: what Tokentide charges "
          "right now (live quotes for video, music and SFX, catalog price × today's multiplier for images and voices).",
          f"Plan priced: {plan['videos']} videos × {plan['shots']} shots × {plan['takes']} takes of {plan['clip_seconds']} s "
          f"(Essential at {report['tiers']['essential']['video_resolution']}, Pro at {report['tiers']['pro']['video_resolution']}, "
          f"Max at {report['tiers']['max']['video_resolution']}; {plan['audio_shots']} shot per video "
          f"with real sound), {plan['keyframes']} product images per shot, {plan['scenes']} backgrounds, ~{plan['vo_chars']} "
          f"characters of voice-over, a {plan['music_seconds']} s track and {plan['sfx']} sound effects per video.", ""]
    L += privacy_warning(models_list)
    L += ["| | Essential | Pro | Max |", "|---|---|---|---|"]
    labels = {"i2v": "Video", "keyframe": "Images: product shots", "scene": "Images: backgrounds", "tts": "Voice",
              "music": "Music", "sfx": "Sound effects"}
    for job in TIER_JOBS:
        def _cell(lv):
            mid = report["tiers"][lv]["models"].get(job)
            d = res[job]["levels"].get(lv)
            if mid and (not d or d.get("id") != mid):
                cand = next((x for x in (res[job]["priced"] + res[job]["rated"]) if x.get("id") == mid), None)
                if cand:
                    d = cand
                elif mid in models:
                    d = describe(models[mid], job)
                    if job == "i2v":
                        usd, _, _, _ = pricer.video(mid, plan["clip_seconds"], report["tiers"][lv]["video_resolution"], False)
                        if usd is not None:
                            d["usd_per_s"] = round(usd / max(1, plan["clip_seconds"]), 4)
                    elif JOBS[job][0] == "music":
                        sec = plan["music_seconds"] if job == "music" else plan["sfx_seconds"]
                        usd, lst, _, _ = pricer.audio(mid, seconds=sec)
                        dur_u = common.audio_duration_for(models[mid], sec)
                        d["price"], d["list_price"] = usd, lst
                        d["quoted"] = {"duration": f"{dur_u}s" if dur_u is not None else "track"}
                        d["quality_source"] = "prior"
            return level_cell(d, job)
        L.append(f"| {labels[job]} | " + " | ".join(_cell(lv) for lv in LEVELS) + " |")
    L.append("| Video clip resolution | " + " | ".join(report["tiers"][lv]["video_resolution"] for lv in LEVELS) + " |")
    L.append("| Clips with sound | " + " | ".join(
        f"`{report['tiers'][lv]['models'].get('i2v_audio') or '—'}`" for lv in LEVELS) + " |")
    L.append("| ≈ per video | " + " | ".join(money(report["tiers"][lv]["per_video_usd"]) for lv in LEVELS) + " |")
    L.append(f"| **{plan['videos']} videos** | " + " | ".join(
        f"**{money(report['tiers'][lv]['total_usd'])}** ({report['tiers'][lv]['label']})" for lv in LEVELS) + " |")
    lts = [report["tiers"][lv].get("lowtide_usd") for lv in LEVELS]
    if any(lts):
        L.append("| with Low Tide (slower, cheaper) | " + " | ".join(f"≈ {money(x)}" if x else "—" for x in lts) + " |")
    L += ["", "All three levels come dynamically from Tokentide's live Pareto frontier (never hardcoded): "
          "Essential = " + LEVEL_WHY["essential"] + "; Pro (Recommended) = " + LEVEL_WHY["pro"] + "; "
          "Max (Flagship) = " + LEVEL_WHY["max"] + " (requiring >=1080p capability for video).", ""]
    if new_releases:
        L += ["## 🆕 Newly released on Tokentide (pending Pareto benchmark — mention optionally to the user)",
              "| job | model | id | added | resolutions | live price |",
              "|---|---|---|---|---|---|"]
        for nr in new_releases:
            r_str = ", ".join(nr["resolutions"]) if nr["resolutions"] else "—"
            age_s = f"{nr['created']} ({nr['age_days']}d ago)" if nr.get("created") else "new"
            L.append(f"| {labels.get(nr['job'], nr['job'])} | {nr['name']} | `{nr['id']}` | {age_s} | {r_str} | {nr['price_label']} |")
        L += ["These models launched recently and are not scored on Artificial Analysis / Arena yet, so they are not placed "
              "on a Pareto level automatically — offer them as an optional test pick (`models.py choose --project <P> <job>=<id>`).", ""]
    if sota_max:
        L += ["## Max — State-of-the-art high-resolution video options (>=1080p; present these when the user picks Max)",
              "| model | id | Pareto / Elo | high-res | audio | end frame | 5s @ 1080p |",
              "|---|---|---|---|---|---|---|"]
        for opt in sota_max:
            tag = " *(Max Pareto pick)*" if opt["default"] else (" 🆕" if opt.get("new_unrated") else "")
            elo = f"Elo {int(round(opt['quality_elo']))}" if opt.get("quality_elo") else ""
            if opt.get("is_pareto") and opt.get("pareto_rank"):
                ar = f"Pareto #{opt['pareto_rank']}" + (f" ({elo})" if elo else "")
            elif elo:
                ar = f"#{opt['arena_rank']} ({elo})" if opt.get("arena_rank") else elo
            elif opt.get("new_unrated"):
                ar = "🆕 pending benchmark"
            else:
                ar = f"#{opt['arena_rank']}" if opt.get("arena_rank") else "latest"
            hr = ", ".join(opt.get("resolutions") or ["1080p"])
            L.append(f"| {opt['name']}{tag} | `{opt['id']}` | {ar} | {hr} | "
                     f"{'yes' if opt['audio'] else 'no'} | {'yes' if opt['end_frame'] else 'no'} | "
                     f"{money(opt.get('clip_usd'))} |")
        L += ["Switch Max video model with: `models.py choose --project <P> --tier max i2v=<id>` (and set `video.resolution` to `1080p` or `4k` in specs).", ""]
    if sota_music or sota_sfx:
        L += ["## Pro & Max — SOTA music & sound-effects options"]
        if sota_music:
            L += ["| music model | id | max dur | instrumental flag | price | best for |",
                  "|---|---|---|---|---|---|"]
            for opt in sota_music:
                tag = " *(Pro & Max default)*" if opt["default"] else ""
                md = f"{int(opt['max_duration'])}s" if opt.get("max_duration") else "~180s (prompt)"
                fi = "native" if opt.get("force_instrumental") else "prompt + verify"
                L.append(f"| {opt['name']}{tag} | `{opt['id']}` | {md} | {fi} | "
                         f"{money(opt.get('price_usd'))}/{opt['quoted_unit']} | {opt['best_for']} |")
            L.append("Switch music model with: `models.py choose --project <P> music=<id>` (e.g. `music=elevenlabs-music-v2-5` for single continuous >3 min tracks with native `force_instrumental`).")
            L.append("")
        if sota_sfx:
            L += ["| SFX model | id | max dur | native loop | price | best for |",
                  "|---|---|---|---|---|---|"]
            for opt in sota_sfx:
                tag = " *(Pro & Max default)*" if opt["default"] else ""
                md = f"{int(opt['max_duration'])}s" if opt.get("max_duration") else "?"
                lp = "yes" if opt.get("supports_loop") else "no"
                L.append(f"| {opt['name']}{tag} | `{opt['id']}` | {md} | {lp} | "
                         f"{money(opt.get('price_usd'))}/{opt['quoted_unit']} | {opt['best_for']} |")
            L.append("Switch SFX model with: `models.py choose --project <P> sfx=<id>` (e.g. `sfx=sonilo-v1-1-sound-effects` for single-pass ambient beds >22 s).")
            L.append("")
    for lv in LEVELS:
        t = report["tiers"][lv]
        if t["missing"] or t["estimated"]:
            L.append(f"- {t['name']}: ESTIMATE — " + "; ".join(
                f"{r['what']}: {r['note']}" for r in t["lines"] if r["basis"] in ("estimate", "missing", "error")))
    L += ["", "## Per job", ""]
    for job in TIER_JOBS:
        r = res[job]
        L.append(f"### {labels[job]} — {JOBS[job][1]}")
        if r["board"] and r["basis"] == "leaderboard":
            if r.get("rating_source") == "pareto":
                what = PARETO_BOARDS.get(r["board"], (r["board"],))[0]
                L.append(f"Rated by Tokentide Pareto frontier (Artificial Analysis + Arena) for {what}: "
                         f"{len(r['rated'])} of {r['recent']} models; frontier: "
                         + (", ".join(f"`{d['id']}`" for d in r["frontier"]) or "none"))
            else:
                what = ARENA_BOARDS.get(r["board"], (r["board"],))[0]
                L.append(f"Rated by Arena for {what}: {len(r['rated'])} of the {r['recent']} most recent models; frontier: "
                         + (", ".join(f"`{d['id']}`" for d in r["frontier"]) or "none"))
        else:
            L.append(f"The skill's own estimate (no leaderboard for this job here): {r['recent']} recent models; "
                     "frontier: " + (", ".join(f"`{d['id']}`" for d in r["frontier"]) or "none"))
        if r["unrated"]:
            unrated_lbl = (
                "Not yet on Tokentide's Pareto snapshot (new, or not benchmarked), so not offered as a level: "
                if r.get("rating_source") == "pareto"
                else "Not rated by Arena (new, or not on its leaderboard), so not offered as a level: "
            )
            L.append(unrated_lbl + ", ".join(f"`{d['id']}`" for d in r["unrated"][:12]))
        if r["unpriced"]:
            L.append("No price: " + ", ".join(f"`{d['id']}` ({d.get('quote_error', 'no price')[:60]})" for d in r["unpriced"][:6]))
        L.append("")
    L += ["Then: `models.py choose --project <P> --tier pro` (or `essential|max`, or `--tier default` alias) and tell the user the models in plain words.",
          "Exact cost of a level for another plan: `models.py cost --project <P> --tier <level> --videos <n>`."]
    text = "\n".join(L) + "\n"
    out_dir = root or Path(".")
    (out_dir / "model_tiers.md").write_text(text, encoding="utf-8")
    common.save_json(out_dir / "model_tiers.json", report)
    print(text)
    print(f"saved {out_dir / 'model_tiers.md'} and model_tiers.json")


# ---------------------------------------------------------------- the user's own models
SUGGEST_JOBS = ("i2v", "i2v_audio", "keyframe", "scene", "tts", "music", "sfx")  # r2v / t2v only when a video needs them
def jobs_of(m) -> list:
    t = m.get("type")
    if t == "video":
        vm = video_mode(m)
        jobs = {"i2v": ["i2v"], "r2v": ["r2v"], "t2v": ["t2v"], "upscale": ["upscale"]}.get(vm, [])
        d = describe(m, "i2v") if vm == "i2v" else {}
        if vm == "i2v" and (d.get("audio") or d.get("audio_guess")):
            jobs.append("i2v_audio")
        return jobs
    if t in ("image", "inpaint"):
        return {"edit": ["keyframe"], "gen": ["scene"], "bg": ["bg_remove"]}.get(image_kind(m), [])
    if t == "tts":
        return ["tts"]
    if t == "music":
        return {"music": ["music"], "sfx": ["sfx"], "tts": ["tts"]}.get(audio_kind(m), [])
    return []


def similarity(q, m) -> float:
    """1.0 for the same model name, else the share of the asked words found in the model's name
    (a version like "3" counts partly for "3.1")."""
    best = 0.0
    for k in model_keys(m):
        if same_model(q, k):
            return 1.0
        qa, ka = list(q[0]) + list(q[1]), set(k[0]) | set(k[1])
        if not qa or not any(t[0].isalpha() and t in ka for t in qa):
            continue  # a shared version number alone ("Sora 2" vs "GPT Image 2") is not similar
        hit = 0.0
        for t in qa:
            if t in ka:
                hit += 1
            elif t[0].isdigit() and any(x.startswith(t + ".") for x in ka):
                hit += 0.6
        best = max(best, hit / max(len(qa), len(ka)) * 0.9)
    return best


def not_default_note(mid) -> str:
    return f" · never a default: use `{NOT_DEFAULT[mid]}` unless the user asks for this exact model" \
        if mid in NOT_DEFAULT else ""


def cmd_match(a):
    root = Path(a.project) if a.project else None
    if root and not a.cache:
        api.use_project(root)
    models = [m for m in catalog(a) if jobs_of(m) and not spec(m).get("offline")]
    report = {"generated": common.now_iso(), "asked": []}
    picks = {}
    for phrase in a.names:
        exact = [m for m in models if m["id"].lower() == phrase.strip().lower()]
        q = name_key(phrase)
        scored = sorted(((1.0 if m in exact else similarity(q, m), m) for m in models),
                        key=lambda x: (-x[0], -(created(x[1]) or dt.datetime.min.replace(tzinfo=dt.timezone.utc)).timestamp()))
        found = [m for s, m in scored if s >= 0.999]
        close = [(s, m) for s, m in scored if 0.35 <= s < 0.999][:5]
        entry = {"asked": phrase, "available": bool(found), "models": [], "closest": []}
        print(f"\n## \"{phrase}\" — " + ("AVAILABLE on Tokentide" if found else "NOT AVAILABLE on Tokentide"))
        for m in found:
            js = jobs_of(m)
            entry["models"].append({"id": m["id"], "name": display_name(m), "jobs": js, "privacy": privacy(m),
                                    "added": created(m).strftime("%Y-%m-%d") if created(m) else None})
            print(f"- `{m['id']}` ({display_name(m)}) · jobs: {', '.join(js)} · {privacy(m)}" + not_default_note(m["id"]))
            for j in js:
                if j in SUGGEST_JOBS:
                    picks.setdefault(j, m["id"])
        if not found:
            for s, m in close:
                entry["closest"].append({"id": m["id"], "name": display_name(m), "jobs": jobs_of(m), "similarity": round(s, 2)})
                print(f"- closest: `{m['id']}` ({display_name(m)}) · jobs: {', '.join(jobs_of(m))}" + not_default_note(m["id"]))
            if not close:
                print("- nothing similar in the catalog")
        report["asked"].append(entry)
    ids = {m["id"] for m in models}
    for j, mid in list(picks.items()):
        if mid in NOT_DEFAULT and NOT_DEFAULT[mid] in ids:
            picks[j] = NOT_DEFAULT[mid]
            print(f"\nNote: the skill uses `{NOT_DEFAULT[mid]}` instead of `{mid}` by default; choose `{mid}` only if the "
                  "user explicitly asks for that exact model.")
    if picks:
        print("\nSuggested (confirm each job with the user; a name can cover several jobs):\n"
              "  models.py choose --project <P> " + " ".join(f"{j}={i}" for j, i in picks.items()))
    if a.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    if root:
        common.save_json(root / "model_match.json", report)


# ---------------------------------------------------------------- cost (the up-front total)
def cmd_cost(a):
    global LANE
    LANE = a.lane or "standard"
    api.set_lane(a.lane)
    root = Path(a.project)
    meta = common.project_meta(root)
    if not meta:
        common.die(f"No project.json in {root}")
    api.use_project(root)
    models = common.load_models(root) if (root / "models.json").is_file() and not a.refresh else \
        {m["id"]: m for m in catalog(argparse.Namespace(project=str(root), cache=None, out=None))}
    if a.tier:
        tiers = common.load_json(root / "model_tiers.json", default={}) or {}
        if a.tier == "default":
            picks = dict((tiers.get("default") or {}).get("models") or {})
        else:
            picks = dict(((tiers.get("tiers") or {}).get(a.tier) or {}).get("models") or {})
        if not picks:
            common.die(f"No level '{a.tier}' in {root}/model_tiers.json — run `models.py tiers --project {root}` first.")
    else:
        picks = dict(meta.get("models") or {})
    for item in a.picks or []:
        if "=" in item:
            job, mid = (x.strip() for x in item.split("=", 1))
            picks[job] = mid
    if not picks:
        common.die("No models chosen yet: `models.py choose --project <P> ...` (or pass --tier / job=id).")
    unknown = [f"{j}={m}" for j, m in picks.items() if m not in models]
    if "bg_remove" not in picks:
        bg = bg_remove_model(models)
        if bg:
            picks["bg_remove"] = bg
    plan = plan_from(a)
    rows = plan_lines(picks, plan, Pricer(models, LANE, fallback_prices(root)))
    s = summarize(rows, plan, models, LANE)
    cap = meta.get("budget_usd")
    spent = common.spent_usd(root)
    out = {"generated": common.now_iso(), "lane": LANE, "tier": a.tier, "plan": plan, "models": picks, "lines": rows,
           **s, "budget_usd": cap, "spent_usd": spent}
    common.save_json(root / "cost_quote.json", out)
    print(f"# {'QUOTE' if s['label'] == 'quote' else 'ESTIMATE'} — {plan['videos']} videos"
          + (f" ({LEVEL_NAMES.get(a.tier, a.tier)} level)" if a.tier else "") + f", {LANE} lane, {common.now_iso()[:16]} UTC\n")
    print("| what | model | how many | each | subtotal | priced by |\n|---|---|---|---|---|---|")
    for r in rows:
        name = display_name(models[r["model"]]) if r["model"] in models else r["model"]
        print(f"| {r['what']} | {name} | {r['count']} × {r['unit']} | {money(r['unit_usd'])} | {money(r['usd'])} | "
              f"{r['basis']}{(': ' + r['note']) if r['note'] and r['basis'] != 'quote' else ''} |")
    print(f"| **Total** | | | | **{money(s['total_usd'])}** | ≈ {money(s['per_video_usd'])} per video |\n")
    if unknown:
        print("Not in the live catalog (not available on Tokentide to this key): " + ", ".join(unknown))
    if s["label"] == "quote":
        print(f"QUOTE: {money(s['total_usd'])} for this plan at Tokentide's prices right now. Prices change through the "
              "UTC day (they fall towards 00:00 UTC); retakes beyond the plan cost extra; failed jobs are refunded.")
    else:
        why = ", ".join(s["missing"] + s["estimated"]) or "some prices"
        print(f"ESTIMATE: about {money(s['total_usd'])} — an estimate, not a quote: the final price may vary "
              f"(no live price for {why}).")
    if s.get("lowtide_usd"):
        print(f"With the Low Tide lane (best-effort, may wait or fall back): about {money(s['lowtide_usd'])}.")
    if cap:
        left = float(cap) - spent
        flag = "fits" if s["total_usd"] <= left + 1e-9 else "is OVER"
        print(f"Budget: this {flag} the project cap (${float(cap):.2f}, ${spent:.2f} spent so far). "
              "Ask the user before raising it.")
    print(f"saved {root / 'cost_quote.json'}")


# ---------------------------------------------------------------- choose / list / show
def cmd_choose(a):
    root = Path(a.project)
    meta = common.project_meta(root)
    if not meta:
        common.die(f"No project.json in {root}")
    known = common.load_models(root)
    picks = meta.setdefault("models", {})
    if not a.tier and not a.picks:
        common.die("Pass --tier default|essential|pro|max and/or job=model_id pairs.")
    if a.tier:
        tiers = common.load_json(root / "model_tiers.json", default={}) or {}
        tier_block = (tiers.get("default") or {}) if a.tier == "default" else ((tiers.get("tiers") or {}).get(a.tier) or {})
        level = tier_block.get("models") or {}
        if not level:
            common.die(f"No level '{a.tier}' in {root}/model_tiers.json — run `models.py tiers --project {root}` first.")
        picks.update({k: v for k, v in level.items() if v})
        meta["models_tier"] = a.tier
        meta["video_resolution"] = tier_block.get("video_resolution") or TIER_RESOLUTION.get(a.tier, "1080p")
    for item in a.picks or []:
        if "=" not in item:
            common.die(f"expected job=model_id, got {item}")
        job, mid = (x.strip() for x in item.split("=", 1))
        if known and mid not in known:
            common.log(f"WARNING: {mid} is not in {root}/models.json — check the id (models.py match \"<name>\")")
        if mid in NOT_DEFAULT:
            common.log(f"NOTE: {mid} is never the default; the skill uses {NOT_DEFAULT[mid]} instead. Keep {mid} only "
                       f"if the user explicitly asked for it; otherwise run `choose {job}={NOT_DEFAULT[mid]}`.")
        picks[job] = mid
    explicit = {x.split("=", 1)[0].strip() for x in (a.picks or []) if "=" in x}
    if "i2v" in explicit and "i2v_audio" not in explicit:  # shots with real sound: the same model when it makes sound
        m = known.get(picks["i2v"])
        if m and (bool_caps(m, "audio") or (bool_caps(m, "audio") is None and family_version(m["id"])[0] in NATIVE_AUDIO_FAMILIES)):
            picks["i2v_audio"] = picks["i2v"]
        elif known:
            common.log(f"{picks['i2v']} makes silent clips: for shots that need real sound, pick a video model with sound "
                       "(models.py tiers / recommend) and `choose i2v_audio=<id>`; until then they use @i2v_audio's "
                       f"current pick ({picks.get('i2v_audio') or 'none'}).")
    if a.picks and not a.tier:
        meta["models_tier"] = "custom"
    meta["models_chosen_at"] = common.now_iso()
    common.save_json(root / "project.json", meta)
    for job, mid in picks.items():
        name = display_name(known[mid]) if mid in known else ""
        print(f"@{job:<10} -> {mid}" + (f"  ({name})" if name and name != mid else ""))
    print('Specs can now use "model": "@<job>" (e.g. "@i2v", "@keyframe").')


def cmd_list(a):
    models = catalog(a)
    if a.type != "all":
        models = [m for m in models if m.get("type") == a.type]
    if a.find:
        f = a.find.lower()
        models = [m for m in models if f in json.dumps(m, ensure_ascii=False).lower()]
    if a.json:
        print(json.dumps(models, indent=2, ensure_ascii=False))
        return
    by_type = {}
    for m in models:
        by_type.setdefault(m.get("type") or "?", []).append(m)
    for t, items in sorted(by_type.items()):
        print(f"\n## {t} ({len(items)})")
        for m in sorted(items, key=lambda x: x.get("id", "")):
            c = created(m)
            mode = video_mode(m) if t == "video" else (image_kind(m) if t in ("image", "inpaint") else
                                                         audio_kind(m) if t == "music" else "")
            flags = [x for x, on in (("OFFLINE", spec(m).get("offline")), ("DEPRECATED", spec(m).get("deprecation"))) if on]
            hits = common.spec_lookup(m, "duration", "resolution", "aspect", "audio", "endimage", "maxinput", "vision")
            extra = "; ".join(f"{k.split('.')[-1]}={json.dumps(v)[:40]}" for k, v in list(hits.items())[:5])
            print(f"- {m.get('id')}  [{privacy(m)}{(' · ' + mode) if mode else ''}{(' · ' + c.strftime('%Y-%m')) if c else ''}]"
                  f"{(' ' + ' '.join(flags)) if flags else ''}  {extra}")
    if not models:
        print("No models matched.", file=sys.stderr)


def accepted_values(m) -> dict:
    """The request values a model accepts, from its catalog entry: {"duration": [...], "resolution": [...],
    "aspect_ratio": [...]}. Tokentide rejects anything else before Venice sees it, and values are case-sensitive."""
    out = {}
    for field, needle in (("duration", "duration"), ("resolution", "resolution"), ("aspect_ratio", "aspect")):
        vals = lists(m, needle)
        if vals:
            out[field] = vals
    return out


def cmd_show(a):
    m = next((x for x in catalog(a) if x.get("id") == a.id), None)
    if not m:
        common.die(f"Model '{a.id}' not found (check the id with `models.py match \"<name>\"` or `models.py list --find ...`)")
    if not a.json:
        acc = accepted_values(m)
        if acc:
            print(f"Accepted values for {a.id} (use them exactly; they are case-sensitive):")
            for field, vals in acc.items():
                print(f"  {field}: {', '.join(vals)}")
            print()
    print(json.dumps(m, indent=2, ensure_ascii=False))


def plan_args(p):
    g = p.add_argument_group("plan (what gets priced)")
    g.add_argument("--videos", type=int, help=f"videos in the batch (default {PLAN['videos']})")
    g.add_argument("--shots", type=int, help=f"shots per video (default {PLAN['shots']})")
    g.add_argument("--takes", type=int, help=f"video takes per shot (default {PLAN['takes']})")
    g.add_argument("--clip-seconds", type=int, help=f"seconds per clip (default {PLAN['clip_seconds']})")
    g.add_argument("--resolution", help=f"clip resolution (default {PLAN['resolution']})")
    g.add_argument("--audio-shots", type=int, help=f"shots per video that need real sound (default {PLAN['audio_shots']})")
    g.add_argument("--keyframes", type=int, help=f"product images per shot (default {PLAN['keyframes']})")
    g.add_argument("--scenes", type=int, help=f"background images per video (default {PLAN['scenes']})")
    g.add_argument("--vo-chars", type=int, help=f"voice-over characters per video (default {PLAN['vo_chars']}; ~15 s)")
    g.add_argument("--music-seconds", type=int, help=f"music track per video (default {PLAN['music_seconds']} s; 0 = none)")
    g.add_argument("--music-cues", type=int, help="number of music cues per video (default auto: 1, or ceil(s/165) for flat-rate models >180s)")
    g.add_argument("--sfx", type=int, help=f"sound effects per video (default {PLAN['sfx']})")
    g.add_argument("--sfx-seconds", type=int, help=f"seconds per sound effect (default {PLAN['sfx_seconds']})")
    g.add_argument("--cutouts", type=int, help=f"product cut-outs for the project (default {PLAN['cutouts']})")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    ti = sub.add_parser("tiers", help="Essential / Pro / Max levels (recommendation)")
    ti.add_argument("--project", help="project folder: caches models.json and writes model_tiers.md/.json there")
    ti.add_argument("--ratings", choices=["arena", "none"], default="arena",
                    help="quality ratings: Arena's open leaderboard dataset (default; cached 24 h in arena.json) or none")
    ti.add_argument("--refresh-ratings", action="store_true", help="read Arena's dataset again even if arena.json is fresh")
    ti.add_argument("--ranks", help="a hand-made ranks.json instead of Arena (format in references/models.md §3)")
    ti.add_argument("--recent", type=int, default=30, help="most recent models considered per job (default 30)")
    ti.add_argument("--max-quotes", type=int, default=15, help="max models quoted per job (Tokentide: 60 quotes/min)")
    ti.add_argument("--no-quote", action="store_true")
    ti.add_argument("--lane", choices=["standard", "lowtide"], help="price everything for this lane")
    ti.add_argument("--cache", help="use a cached models.json instead of refetching")
    plan_args(ti)
    ma = sub.add_parser("match", help="find the models the user names in the live catalog")
    ma.add_argument("names", nargs="+", help='model names as the user wrote them, e.g. "Kling 4" "nano banana 2.1"')
    ma.add_argument("--project")
    ma.add_argument("--cache")
    ma.add_argument("--json", action="store_true")
    co = sub.add_parser("cost", help="total price of a planned batch (quote or estimate)")
    co.add_argument("--project", required=True)
    co.add_argument("--tier", choices=("default", *LEVELS), help="price default or a level from model_tiers.json")
    co.add_argument("picks", nargs="*", help="job=model_id overrides, e.g. i2v=kling-v4-image-to-video")
    co.add_argument("--lane", choices=["standard", "lowtide"])
    co.add_argument("--refresh", action="store_true", help="refetch the catalog instead of using models.json")
    plan_args(co)
    li = sub.add_parser("list")
    li.add_argument("--type", default="all", help="all|" + "|".join(TYPES))
    li.add_argument("--find")
    li.add_argument("--out", help="cache raw catalog JSON here (e.g. <project>/models.json)")
    li.add_argument("--cache", help="read a cached models.json instead of the API")
    li.add_argument("--json", action="store_true")
    sh = sub.add_parser("show")
    sh.add_argument("id")
    sh.add_argument("--cache")
    sh.add_argument("--json", action="store_true", help="only the raw catalog entry")
    r = sub.add_parser("recommend", help="detailed options per job")
    r.add_argument("--project", help="project folder: caches models.json and writes model_options.md/.json there")
    r.add_argument("--jobs", help="comma list (default keyframe,scene,i2v,i2v_audio,r2v,tts,music,sfx); also t2v, upscale")
    r.add_argument("--ratings", choices=["arena", "none"], default="arena", help="quality ratings source (default arena)")
    r.add_argument("--refresh-ratings", action="store_true")
    r.add_argument("--ranks", help="a hand-made ranks.json instead of Arena (see references/models.md)")
    r.add_argument("--duration", type=int, default=5, help="standard clip length for quotes (s)")
    r.add_argument("--resolution", default="1080p")
    r.add_argument("--max-quotes", type=int, default=10, help="max models quoted per job (Tokentide: 60 quotes/min)")
    r.add_argument("--no-quote", action="store_true")
    r.add_argument("--lane", choices=["standard", "lowtide"], help="price everything for this lane")
    r.add_argument("--cache", help="use a cached models.json instead of refetching")
    c = sub.add_parser("choose")
    c.add_argument("--project", required=True)
    c.add_argument("--tier", choices=("default", *LEVELS), help="take every job's model from default or a level of model_tiers.json")
    c.add_argument("picks", nargs="*", help="job=model_id, e.g. i2v=kling-v3-pro-image-to-video (overrides --tier)")
    a = ap.parse_args()
    {"tiers": cmd_tiers, "match": cmd_match, "cost": cmd_cost, "list": cmd_list, "show": cmd_show,
     "recommend": cmd_recommend, "choose": cmd_choose}[a.cmd](a)


if __name__ == "__main__":
    try:
        main()
    except api.APIError as e:
        common.die(str(e))
