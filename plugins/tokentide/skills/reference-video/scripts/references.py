"""Compile a local shot plan into model-specific Tokentide queue bodies. No network calls."""

from __future__ import annotations

import base64
import hashlib
import json
import math
import re
import tempfile
from pathlib import Path

from shared import api, common


def require(ok, message):
    if not ok:
        raise ValueError(message)


def fields(obj, allowed):
    require(isinstance(obj, dict), "Expected a JSON object")
    extra = set(obj) - set(allowed.split())
    require(not extra, f"Unsupported fields: {sorted(extra)}. Only stills, audio and extracted notes are inputs.")


def name(value):
    require(isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9_-]+", value), f"Invalid ID: {value!r}")
    return value


def text(value):
    require(isinstance(value, str) and value.strip(), "Expected non-empty text")
    return value


def number(value):
    require(type(value) in (float, int) and math.isfinite(value) and value >= 0, f"Invalid value: {value!r}")
    return value


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()


def file_digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def mode(model):
    for kind in ("reference", "image", "text"):
        if f"-{kind}-to-video" in model:
            return kind
    if model.endswith(("-first-last-frame-to-video", "-transition")):
        return "image"
    return None


def audio_limits(model, caps):
    """(count, min seconds, max seconds each, combined seconds). audio_input is NOT an R2V array flag."""
    if mode(model) != "reference":
        return (1, 0, 30, 30) if caps.get("audio_input") else None
    if model.startswith("muse-video-2-"):
        return 5, 0, 30, 150
    if model.startswith("seedance-2-5-"):
        return 10, 2, 30, 30
    if model.startswith("seedance-2-0-"):
        return 3, 2, 15, 15
    if model.startswith(("wan-3-0-", "happywan-", "magi-2-")):
        return 5, 1, 15, 15
    if caps.get("audio_input") or model.startswith(("flux-3-1-", "pixverse-v7-")):
        return 10, 2, 15, 15
    return None


def still(path, caps):
    with path.open("rb") as f:
        head = f.read(64 * 1024)
    ext = api.sniff(head)[0]
    require(
        ext in ("jpg", "png", "webp")
        and not (ext == "webp" and b"ANIM" in head)
        and not (ext == "png" and b"acTL" in head),
        f"{path.name}: use a single PNG, JPEG or WebP still",
    )
    info = common.probe(path)
    w, h = info["width"], info["height"]
    require(w and h and not info["has_audio"], f"{path.name}: invalid still")
    minimum = caps.get("reference_image_min_short_side_pixels") or 1
    require(min(w, h) >= minimum, f"{path.name}: short edge must be at least {minimum}px")
    require(
        (caps.get("reference_image_min_aspect_ratio") or 0)
        < w / h
        < (caps.get("reference_image_max_aspect_ratio") or math.inf),
        f"{path.name}: unsupported aspect ratio",
    )
    return info


def sound(path):
    info = common.probe(path)
    require(
        info["has_audio"] and not info["width"] and info["duration"] > 0,
        f"{path.name}: expected an audio-only recording",
    )
    # MP3 and AAC container durations can include padding. Measure the decoded sample clock.
    progress = common.ffmpeg(
        ["-i", path, "-map", "0:a:0", "-af", "asetpts=N/SR/TB", "-progress", "pipe:1", "-f", "null", "-"]
    ).stdout
    times = re.findall(r"^out_time_us=(\d+)$", progress, re.MULTILINE)
    require(times and int(times[-1]) > 0, f"{path.name}: could not decode sound")
    return int(times[-1]) / 1_000_000


def pack(body, caps):
    """Account for audio, escaped prompt and nested arrays before distributing the remaining bytes."""
    images = []

    def collect(v):
        if isinstance(v, Path):
            images.append(v)
            return ""
        raise TypeError(type(v))

    overhead = len(json.dumps(body, default=collect).encode())
    left = (api.MAX_BODY - overhead - 32 * len(images)) * 3 // 4
    require(left > 0, "Audio alone exceeds the request budget. Prepare shorter clean WAV/MP3 samples.")
    encoded = {}
    # Redistribute unused capacity from small images to larger ones, preserving originals where possible.
    for i, path in enumerate(sorted(images, key=lambda p: p.stat().st_size)):
        still(path, caps)
        budget = left // (len(images) - i)
        require(budget > 0, "References exceed the 4.5 MB request limit")
        encoded[path] = api.encode_image(path, mode="data-url", max_bytes=budget, keep_png=False)
        raw = base64.b64decode(encoded[path].split(",", 1)[1])
        if len(raw) < path.stat().st_size:
            with tempfile.TemporaryDirectory() as tmp:
                reduced = Path(tmp) / path.name
                reduced.write_bytes(raw)
                still(reduced, caps)
            print(f"  Reduced {path.name} to {len(raw)} bytes to fit the request. Check fine details.")
        left -= len(raw)
    payload = json.dumps(body, default=encoded.__getitem__)
    require(len(payload.encode()) <= api.MAX_BODY, "References exceed 4.5 MB. Reduce files or split the shot.")
    return json.loads(payload)


class Plan:
    def __init__(self, path):
        self.root = Path(path).resolve().parent
        data = self.data = common.load_json(path)
        fields(data, "id prompt model resolution canvas anchors assets rules always shots tracks overlays")
        self.id = name(data["id"])
        self.dir = self.root / "output" / self.id
        self.log = self.dir / "logs"
        self.shots = data["shots"]
        self.assets = data["assets"]
        self.rules = data.get("rules", {})
        text(data["prompt"])
        require(self.assets and self.shots, "Provide references and at least one shot")
        canvas = data["canvas"]
        fields(canvas, "width height fps")
        self.w, self.h, self.fps = (canvas[k] for k in ("width", "height", "fps"))
        require(
            all(type(x) is int and x > 0 for x in (self.w, self.h, self.fps)) and not (self.w % 2 or self.h % 2),
            "Use even dimensions and a positive integer frame rate",
        )
        gcd = math.gcd(self.w, self.h)
        self.aspect = f"{self.w // gcd}:{self.h // gcd}"
        self.ids = []
        self.timeline = []
        used, assigned = set(), set()
        end = 0
        for s in self.shots:
            fields(
                s,
                "id model resolution duration direction beats refs opening end_state carry start end keyframes "
                "native_audio takes in out dissolve",
            )
            sid = name(s["id"])
            require(sid not in self.ids, f"Duplicate shot {sid}")
            text(s["direction"])
            text(s["end_state"])
            require(re.fullmatch(r"[1-9]\d*s", s["duration"]), f"{sid}: give duration as whole seconds, e.g. 5s")
            require(type(s.get("takes", 1)) is int and s.get("takes", 1) >= 1, f"{sid}: invalid take count")
            require(
                type(s.get("carry", False)) is bool and type(s.get("native_audio", True)) is bool,
                f"{sid}: carry and native_audio must be booleans",
            )
            require(not s.get("carry") or self.ids, "The first shot has no previous frame")
            require(
                not s.get("carry") or ("start" not in s and "opening" not in s), f"{sid}: choose carry or a new opening"
            )
            if "opening" in s:
                text(s["opening"])
            self.ids.append(sid)
            duration = int(s["duration"][:-1])
            begin, stop = number(s.get("in", 0)), number(s.get("out", duration))
            overlap = number(s.get("dissolve", 0))
            require(0 <= begin < stop <= duration, f"{sid}: invalid in/out range")
            require(
                all(abs(x * self.fps - round(x * self.fps)) < 0.0001 for x in (begin, stop, overlap)),
                f"{sid}: choose trim and dissolve times on {self.fps} fps frame boundaries",
            )
            require(
                overlap < stop - begin
                and (
                    not overlap
                    or (self.timeline and overlap < end - self.timeline[-1]["start"] - self.timeline[-1]["dissolve"])
                ),
                f"{sid}: dissolve needs clean frames on both sides",
            )
            start = end - overlap
            end = start + stop - begin
            self.timeline.append(
                {"id": sid, "start": start, "end": end, "source_in": begin, "source_out": stop, "dissolve": overlap}
            )
            used.update(self.refs(s))
            assigned.update(self.beats(s))
            for key in ("start", "end"):
                if key in s:
                    used.add(s[key])
            for frame in s.get("keyframes", []):
                fields(frame, "image frame")
                used.add(frame["image"])
        self.duration = end
        for key, asset in self.assets.items():
            name(key)
            fields(asset, "image audio source role angles voice")
            text(asset["role"])
            require(sum(k in asset for k in ("image", "audio", "source")) == 1, f"{key}: choose one reference type")
            if "source" in asset:
                src = text(asset["source"])
                require(
                    not re.search(r"\.(mp4|mov|webm|mkv|avi|m4v)(?:$|[?# ])", src, re.IGNORECASE),
                    "Video inputs are excluded. Use a written brief or a supplied still.",
                )
            if "voice" in asset or "angles" in asset:
                require("image" in asset, f"{key}: only an image can have a voice or angles")
                require(
                    any(key in self.refs(s) for s in self.shots),
                    f"{key}: include in refs to use its paired voice or angles",
                )
                require(
                    not ("voice" in asset and "angles" in asset),
                    f"{key}: paired voices and angle groups need different models",
                )
            if "voice" in asset:
                used.add(asset["voice"])
        for t in data.get("tracks", []):
            fields(t, "asset at gain")
            used.add(t["asset"])
            d = sound(self.file(t["asset"], "audio"))
            require(number(t.get("gain", 1)) > 0, "Expected positive track gain")
            require(
                number(t.get("at", 0)) + d <= end + 0.005,
                f"{t['asset']}: recording would be cut off. Extend the picture or choose an approved excerpt.",
            )
        for ov in data.get("overlays", []):
            fields(ov, "asset x y width start end")
            used.add(ov["asset"])
            info = still(self.file(ov["asset"], "image"), {})
            require(0 <= number(ov.get("start", 0)) < number(ov.get("end", end)) <= end, "Invalid overlay times")
            require(
                all(type(ov[k]) is int and ov[k] >= 0 for k in ("x", "y", "width"))
                and ov["width"] > 0
                and ov["x"] + ov["width"] <= self.w
                and ov["y"] + round(ov["width"] * info["height"] / info["width"]) <= self.h,
                "Invalid overlay coordinates",
            )
        require(used == set(self.assets), f"Unused or missing assets: {sorted(used ^ set(self.assets))}")
        require(assigned == set(self.rules), f"Unassigned or missing rules: {sorted(assigned ^ set(self.rules))}")
        require(len(self.shots) == 1 or self.rules, "Map the prompt to rules and beats for a multi-shot sequence")

    def refs(self, s):
        return self.data.get("anchors", []) + s.get("refs", [])

    def beats(self, s):
        return self.data.get("always", []) + s.get("beats", [])

    def model(self, s):
        return s.get("model") or self.data["model"]

    def local(self, value):
        path = (self.root / text(value)).resolve()
        require(
            path.is_file() and self.root in path.parents and self.dir not in path.parents,
            f"Expected a local reference file inside the project: {value}",
        )
        return path

    def file(self, key, kind):
        require(key in self.assets and kind in self.assets[key], f"{key}: expected {kind} asset")
        return self.local(self.assets[key][kind])

    def fingerprint(self):
        paths = []
        for asset in self.assets.values():
            paths.extend(self.local(asset[k]) for k in ("image", "audio") if k in asset)
            paths.extend(self.local(p) for p in asset.get("angles", []))
        return digest([self.data, [file_digest(p) for p in paths]])

    def index(self, sid):
        require(sid in self.ids, f"Unknown shot {sid}")
        return self.ids.index(sid)


def compile_shot(plan, i, spec, previous=None):
    """previous is a still extracted from our selected output, or deferred during preflight."""
    shot = plan.shots[i]
    model = plan.model(shot)
    caps = spec["constraints"]
    kind = mode(model)
    require(
        kind and not spec.get("offline") and not caps.get("video_input"),
        f"{model}: use an available reference, still or text model without video input",
    )
    kling = model.startswith(("kling-o3-pro-", "kling-o3-standard-", "kling-v3-4k-")) and kind == "reference"
    seedance = model.startswith("seedance-")
    duration = shot["duration"]
    require(duration in caps["durations"], f"{model}: unsupported duration {duration}")
    body = {"model": model, "duration": duration}
    if caps.get("resolutions"):
        res = shot.get("resolution", plan.data.get("resolution"))
        require(res in caps["resolutions"], f"{model}: choose resolution from {caps['resolutions']}")
        body["resolution"] = res
    elif shot.get("resolution", plan.data.get("resolution")):
        raise ValueError(f"{model}: omit resolution (override the plan with null)")
    if caps.get("aspect_ratios"):
        require(plan.aspect in caps["aspect_ratios"], f"{model}: unsupported aspect {plan.aspect}")
        body["aspect_ratio"] = plan.aspect
    if model.startswith(("seedance-2-0-", "seedance-2-5-")):
        body["bitrate_mode"] = "high"

    refs = plan.refs(shot)
    require(len(refs) == len(set(refs)), f"{shot['id']}: duplicate reference")
    images, elements, audio, cues = [], [], [], []
    paired = caps.get("per_reference_audio", False)

    def tag(what, idx):
        if seedance:
            return f"<{what} {idx}>"
        return f"@{what}{idx}"

    def attach_sound(key, minimum=0, maximum=30):
        path = plan.file(key, "audio")
        length = sound(path)
        require(minimum <= length <= maximum, f"{key}: supply a {minimum}–{maximum}s audio excerpt")
        require(path.stat().st_size <= api.MAX_BODY, f"{key}: supply a smaller WAV/MP3 excerpt")
        raw = path.read_bytes()
        mime = api.sniff(raw)[1]
        require(mime in ("audio/mpeg", "audio/wav"), f"{key}: prepare a WAV or MP3 reference")
        return "data:" + mime + ";base64," + base64.b64encode(raw).decode(), length

    for key in refs:
        a = plan.assets[key]
        role = a["role"]
        if "source" in a:
            cues.append(role)
        elif "audio" in a:
            audio.append(key)
        else:
            require(kind == "reference", f"{model}: supply the starting still via start or choose R2V")
            image = plan.file(key, "image")
            if "angles" in a:
                require(kling and len(a["angles"]) <= 3, f"{key}: use Kling elements with up to 3 additional angles")
                elements.append(
                    {
                        "frontal_image_url": image,
                        "reference_image_urls": [plan.local(p) for p in a["angles"]] or [image],
                    }
                )
                cues.append(f"Use {tag('Element', len(elements))} for {role}")
            else:
                images.append({"image_url": image} if paired else image)
                label = tag("Image", len(images))
                cues.append(f"Refer to {label} for {role}")
            if "voice" in a:
                require(paired, f"{model}: cannot pair a voice with each image. Choose a per_reference_audio model.")
                voice = a["voice"]
                images[-1]["audio_url"] = attach_sound(voice)[0]
                cues.append(f"Use the paired voice of {label} for {plan.assets[voice]['role']}")
    if shot.get("carry"):
        frame = previous or "pending-still"
        if kind == "image" or kling:
            body["image_url"] = frame
        else:
            require(kind == "reference", "Frame handoff requires a model that accepts stills")
            images.append({"image_url": frame} if paired else frame)
            cues.append(
                f"Use {tag('Image', len(images))} only for opening positions and light. Keep original identities."
            )
    for key, field in (("start", "image_url"), ("end", "end_image_url")):
        if key in shot:
            require(
                kind == "image" or kling or (key == "start" and model.startswith("kling-v4-")),
                f"{model}: use a compatible frame model for {key}",
            )
            body[field] = plan.file(shot[key], "image")
            cues.append(f"{key.capitalize()} frame — {plan.assets[shot[key]]['role']}")
    frames = shot.get("keyframes", [])
    if frames:
        require(
            caps.get("keyframes")
            or caps.get("supports_keyframes")
            or spec.get("capabilities", {}).get("supportsKeyframes"),
            "No advertised keyframe support. Split at the pins and use adjacent start/end stills.",
        )
        indices = [f["frame"] for f in frames]
        require(
            len(indices) <= 10
            and all(type(j) is int and 0 <= j <= int(duration[:-1]) * 24 for j in indices)
            and indices == sorted(set(indices)),
            "Use up to 10 increasing, unique 24 fps frame indices in range",
        )
        body["keyframes"] = [{"frame_index": f["frame"], "image_url": plan.file(f["image"], "image")} for f in frames]
        cues.extend(f"At frame {f['frame']} — {plan.assets[f['image']]['role']}" for f in frames)

    if kind == "image":
        require("image_url" in body or frames, f"{model}: supply a starting still")
        if model.endswith(("-transition", "-first-last-frame-to-video")):
            require("end_image_url" in body, f"{model}: supply an end still")
    if kind == "reference":
        require(images or elements or "image_url" in body or frames, f"{model}: supply at least one visual reference")
    if elements:
        require(len(elements) <= 4, "At most four Kling elements")
        body["elements"] = elements
    if images:
        limit = 4 if kling else 5 if paired else 50
        for prefix, count in (
            ("muse-video-2-", 20),
            ("seedance-2-0-", 9),
            ("seedance-2-5-flash-", 10),
            ("seedance-2-5-", 30),
            ("wan-3-0-", 10),
            ("grok-imagine-", 7),
            ("kling-v4-", 10),
            ("magi-2-", 10),
            ("flux-3-1-", 8),
        ):
            if model.startswith(prefix):
                limit = min(limit, count)
        require(len(images) <= limit, f"{model}: up to {limit} images including any handoff")
        body["scene_image_urls" if kling else "image_references" if paired else "reference_image_urls"] = images
    if audio:
        limits = audio_limits(model, caps)
        require(limits, f"{model}: no supported audio donor route. Pair voices, change model or use local tracks.")
        count, minimum, maximum, total = limits
        require(len(audio) <= count, f"{model}: at most {count} audio references")
        parts = [attach_sound(key, minimum, maximum) for key in audio]
        require(sum(p[1] for p in parts) <= total, f"{model}: audio references exceed {total}s combined")
        if kind == "reference":
            body["reference_audio_urls"] = [p[0] for p in parts]
        else:
            body["audio_url"] = parts[0][0]
        for j, key in enumerate(audio, 1):
            label = tag("Audio", j) if kind == "reference" else "the supplied audio"
            cues.append(f"Refer to {label} for {plan.assets[key]['role']}")
    conditioned = bool(audio or any("voice" in plan.assets[k] for k in refs))
    native = shot.get("native_audio", bool(caps.get("audio") or conditioned) and not plan.data.get("tracks"))
    require(not native or caps.get("audio") or conditioned, f"{model}: cannot provide native audio")
    if caps.get("audio_configurable"):
        body["audio"] = native or conditioned
    if "opening" in shot or i:
        cues.append("Opening state — " + (shot.get("opening") or plan.shots[i - 1]["end_state"]))
    cues += [text(plan.rules[k]) for k in plan.beats(shot)]
    if not plan.rules:
        cues.append(plan.data["prompt"])
    cues.extend([shot["direction"], "End state — " + shot["end_state"]])
    body["prompt"] = "\n".join(cues)
    limit = min(32000, caps.get("prompt_character_limit") or 2500)
    require(len(body["prompt"]) <= limit, f"{shot['id']}: prompt exceeds {limit} characters. Split the shot.")
    return pack(body, caps), native
