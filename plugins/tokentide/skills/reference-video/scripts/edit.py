"""One picture encode, one continuous soundtrack, and evidence for the final cut review."""

from __future__ import annotations

import re
import tempfile
from pathlib import Path

from references import require
from shared import assemble, common, qa


def frame(clip, t, dest, before=False):
    """For handoff, use the actual last frame before the retained out point (even on variable fps)."""
    dest.unlink(missing_ok=True)
    start = max(0, t - 0.5) if before else t
    pick = ["-t", f"{t - start:.8f}", "-vsync", "0", "-update", "1"] if before else ["-frames:v", "1"]
    common.ffmpeg(["-y", "-ss", f"{start:.8f}", "-i", clip, "-an", *pick, dest])
    require(dest.is_file(), f"No frame near {t:g}s in {clip.name}. Inspect the trim.")


def render(plan, selected, reviews):
    # A single graph avoids lossy intermediate clips. Overlap times belong to the incoming shot.
    fps, w, h = plan.fps, plan.w, plan.h
    args, filters, audio = ["-y"], [], []

    def add(src, loop=False):
        idx = args.count("-i")
        if loop:
            args.extend(["-loop", "1", "-t", plan.duration])
        args.extend(["-i", src])
        return idx

    def sound(idx, delay, gain, trim=""):
        label = f"[a{idx}]"
        filters.append(
            f"[{idx}:a]{trim}aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,"
            f"volume={gain},adelay={round(delay * 48000)}S:all=1{label}"
        )
        audio.append(label)

    require(len(selected) == len(plan.timeline), "Every shot must have a reviewed take")
    picture = "[v0]"
    for i, (clip, native) in enumerate(selected):
        entry = plan.timeline[i]
        idx = add(clip)
        start, stop, overlap = entry["start"], entry["end"], entry["dissolve"]
        begin, end = entry["source_in"], entry["source_out"]
        count = round((end - begin) * fps)
        filters.append(
            f"[{idx}:v]setpts=PTS-STARTPTS,fps={fps},trim=start_frame={round(begin * fps)}:"
            f"end_frame={round(begin * fps) + count},setpts=PTS-STARTPTS,tpad=stop=1:stop_mode=clone,"
            f"scale={w}:{h}:force_original_aspect_ratio=decrease:flags=lanczos,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,"
            f"format=yuv420p,fps={fps},trim=end_frame={count},settb=AVTB[v{i}]"
        )
        if i:
            join = f"xfade=transition=fade:duration={overlap}:offset={start}" if overlap else "concat=n=2:v=1:a=0"
            # xfade can end at its last PTS, one frame short of its intended duration. Give fps a
            # lookahead frame, then trim to the absolute frame count so errors never accumulate.
            filters.append(
                f"{picture}[v{i}]{join},tpad=stop=1:stop_mode=clone,fps={fps},"
                f"trim=end_frame={round(stop * fps)},settb=AVTB[j{i}]"
            )
            picture = f"[j{i}]"
        if native:
            after = plan.timeline[i + 1]["dissolve"] if i + 1 < len(selected) else 0
            fade_in, fade_out = overlap or 0.008, after or 0.008
            sound(
                idx,
                start,
                1,
                f"atrim=start={begin}:end={end},asetpts=PTS-STARTPTS,"
                f"afade=t=in:d={fade_in}:curve=qsin,afade=t=out:st={stop - start - fade_out}:d={fade_out}:curve=qsin,",
            )
    for ov in plan.data.get("overlays", []):
        idx = add(plan.file(ov["asset"], "image"), loop=True)
        filters.append(f"[{idx}:v]scale={ov['width']}:-1:flags=lanczos,format=rgba[o{idx}]")
        filters.append(
            f"{picture}[o{idx}]overlay={ov['x']}:{ov['y']}:shortest=1:"
            f"enable='gte(t,{ov.get('start', 0)})*lt(t,{ov.get('end', plan.duration)})'[p{idx}]"
        )
        picture = f"[p{idx}]"
    tracks = plan.data.get("tracks", [])
    for track in tracks:
        sound(add(plan.file(track["asset"], "audio")), track.get("at", 0), track.get("gain", 1))
    if audio:
        filters.append(
            "".join(audio) + f"amix=inputs={len(audio)}:duration=longest:normalize=0,"
            f"apad,atrim=duration={plan.duration}[mix]"
        )
    master = plan.dir / "master.mp4"
    with tempfile.TemporaryDirectory(dir=plan.dir) as tmp:
        pic, mix, out = (Path(tmp) / s for s in ("picture.mp4", "mix.wav", "master.mp4"))
        cmd = args + [
            "-filter_complex_threads",
            "2",
            "-filter_complex",
            ";".join(filters),
            "-map",
            picture,
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "slow",
            "-crf",
            "15",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            pic,
        ]
        if audio:
            cmd += ["-map", "[mix]", "-c:a", "pcm_f32le", mix]
        common.ffmpeg(cmd)
        if not audio:
            pic.replace(out)
        elif len(audio) == 1 and tracks:
            # One supplied recording plays through the edit at its original speed and specified gain.
            common.ffmpeg(
                [
                    "-y",
                    "-i",
                    pic,
                    "-i",
                    mix,
                    "-map",
                    "0:v",
                    "-map",
                    "1:a",
                    "-c:v",
                    "copy",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "256k",
                    "-movflags",
                    "+faststart",
                    out,
                ]
            )
        else:
            assemble.mux(pic, mix, out, {"lufs": -14, "true_peak": -1.5, "lra": 11})
        # A longer audio track can conceal missing picture frames in the container's duration.
        progress = common.ffmpeg(
            ["-i", out, "-map", "0:v:0", "-progress", "pipe:1", "-f", "null", "-"]  # FFmpeg 6 counts no copied frames
        ).stdout
        counts = re.findall(r"^frame=(\d+)", progress, re.MULTILINE)
        require(counts and int(counts[-1]) == round(plan.duration * fps), "Frame count differs from the edit plan")
        info = common.probe(out)
        require(
            (info["width"], info["height"]) == (w, h)
            and info["has_audio"] == bool(audio)
            and abs(info["duration"] - plan.duration) <= 1 / fps + 0.005
            and abs((info["fps"] or 0) - fps) < 0.01,
            f"Master differs from timeline ({info['width']}x{info['height']}, {info['duration']}s, "
            f"{info['fps']} fps, audio={info['has_audio']}). Inspect sources and trims.",
        )
        out.replace(master)
    report = {
        "prompt": plan.data["prompt"],
        "timeline": plan.timeline,
        "rules": plan.rules,
        "roles": {key: asset["role"] for key, asset in plan.assets.items()},
        "references": {s["id"]: plan.refs(s) for s in plan.shots},
        "frames": int(counts[-1]),
        "beats": {s["id"]: plan.beats(s) for s in plan.shots},
        "selections": reviews,
        "tracks": tracks,
        "duration": info["duration"],
        "native_audio": [n for _, n in selected],
    }
    common.save_json(plan.dir / "review.json", report)
    # First clean frame, midpoint and last clean frame of every shot, after mastering.
    sheets = plan.dir / "qa"
    sheets.mkdir(exist_ok=True)
    qa.motion_report(master, sheets / "master_motion", plan.timeline)
    strip = []
    for i, e in enumerate(plan.timeline):
        start = e["start"] + e["dissolve"]
        end = plan.timeline[i + 1]["start"] if i + 1 < len(selected) else plan.duration
        for label, t in (("in", start), ("mid", (start + end) / 2), ("out", end)):
            dst = sheets / f"{e['id']}_{label}.png"
            frame(master, t, dst, before=label == "out")
            strip.append(dst)
        if len(strip) == 18 or i == len(selected) - 1:
            qa.make_sheet(strip, sheets / f"continuity_{i // 6 + 1:02d}.jpg", cols=3)
            strip.clear()
    print(f"{master} · {info['duration']:g}s. Review the cut sheets in {sheets}, then watch and listen end to end.")
