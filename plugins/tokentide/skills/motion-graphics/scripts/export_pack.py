#!/usr/bin/env python3
"""Render the full Agency Delivery Pack from a Motion Graphics Studio project:
  1. master_clean_no_text.mp4    (showText=false, 60 fps, H.264 High CRF 16, -14 LUFS audio)
  2. master_preview_with_text.mp4 (showText=true,  60 fps, H.264 High CRF 16, -14 LUFS audio)
  3. overlay_alpha.webm          (optional --alpha: transparentBg=true, showText=false, VP9 yuva420p)
  4. audio_stems/                (music_stem.wav, sfx_stem.wav, master_mix.wav)
  5. props.json                  (editable localization config)
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import common


def find_chrome() -> str | None:
    for c in (
        os.environ.get("REMOTION_CHROME_EXECUTABLE", ""),
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        shutil.which("google-chrome") or "",
        shutil.which("chromium") or "",
    ):
        if c and Path(c).exists():
            return c
    return None


def build_audio_stems(root: Path, props: dict, duration_s: float, fps: int, ff: str) -> Path | None:
    stems_dir = root / "renders" / "audio_stems"
    stems_dir.mkdir(parents=True, exist_ok=True)
    pub = root / "remotion" / "public"

    music_cfg = props.get("music") or {}
    music_rel = music_cfg.get("file")
    music_vol = float(music_cfg.get("volume", 0.28))
    sfx_cues = props.get("sfxCues") or []

    music_stem = stems_dir / "music_stem.wav"
    sfx_stem = stems_dir / "sfx_stem.wav"
    master_wav = stems_dir / "master_mix.wav"

    has_music = False
    if music_rel:
        mpath = pub / music_rel.lstrip("/")
        if mpath.exists():
            fade_out = max(0.0, duration_s - 1.4)
            af = (
                f"aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
                f"atrim=0:{duration_s:.3f},asetpts=PTS-STARTPTS,"
                f"highpass=f=35,volume={music_vol:.4f},"
                f"afade=t=in:st=0:d=0.45,afade=t=out:st={fade_out:.3f}:d=1.4"
            )
            subprocess.run([ff, "-y", "-stream_loop", "-1", "-i", str(mpath), "-af", af,
                            "-t", f"{duration_s:.3f}", "-c:a", "pcm_s24le", str(music_stem)],
                           check=True, capture_output=True)
            has_music = True

    has_sfx = False
    valid_cues = []
    for cue in sfx_cues:
        rel = cue.get("file")
        if not rel:
            continue
        spath = pub / rel.lstrip("/")
        if spath.exists():
            valid_cues.append((spath, int(cue.get("frame", 0)), float(cue.get("volume", 0.65))))

    if valid_cues:
        inputs = ["-f", "lavfi", "-t", f"{duration_s:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
        fc = ["[0:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo[base]"]
        mix_labels = ["[base]"]
        for idx, (spath, frame, vol) in enumerate(valid_cues, start=1):
            inputs += ["-i", str(spath)]
            delay_ms = int(round((frame / fps) * 1000.0))
            fc.append(
                f"[{idx}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
                f"afade=t=in:st=0:d=0.015,volume={vol:.4f},adelay={delay_ms}|{delay_ms}[s{idx}]"
            )
            mix_labels.append(f"[s{idx}]")
        fc.append(
            f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:normalize=0:duration=first,"
            f"atrim=0:{duration_s:.3f},alimiter=limit=0.92[sfxout]"
        )
        subprocess.run([ff, "-y", *inputs, "-filter_complex", ";".join(fc),
                        "-map", "[sfxout]", "-t", f"{duration_s:.3f}", "-c:a", "pcm_s24le", str(sfx_stem)],
                       check=True, capture_output=True)
        has_sfx = True

    if not has_music and not has_sfx:
        return None

    if has_music and has_sfx:
        fc = (
            "[0:a][1:a]amix=inputs=2:normalize=0:duration=first,"
            "loudnorm=I=-14:TP=-1.5:LRA=11[out]"
        )
        subprocess.run([ff, "-y", "-i", str(music_stem), "-i", str(sfx_stem),
                        "-filter_complex", fc, "-map", "[out]", "-ar", "48000",
                        "-c:a", "pcm_s24le", str(master_wav)],
                       check=True, capture_output=True)
    else:
        src = music_stem if has_music else sfx_stem
        subprocess.run([ff, "-y", "-i", str(src), "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
                        "-ar", "48000", "-c:a", "pcm_s24le", str(master_wav)],
                       check=True, capture_output=True)

    print(f"[audio] Stems built -> {stems_dir}")
    return master_wav


def remotion_render(rem_dir: Path, composition: str, out_path: Path, props_dict: dict,
                    *, codec: str = "h264", crf: int = 16, image_format: str = "jpeg",
                    pixel_format: str = "yuv420p", extra_args: list[str] | None = None):
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tf:
        json.dump(props_dict, tf, indent=2)
        props_file = tf.name
    try:
        cmd = [
            "npx", "remotion", "render", "src/index.ts", composition, str(out_path),
            "--props", props_file,
            "--codec", codec,
            "--crf", str(crf),
            "--image-format", image_format,
            "--pixel-format", pixel_format,
            "--concurrency", "3",
            "--muted",
            "--overwrite",
        ]
        chrome = find_chrome()
        if chrome:
            cmd += ["--browser-executable", chrome]
        if extra_args:
            cmd += extra_args
        print(f"[render] {composition} -> {out_path.name}")
        subprocess.run(cmd, cwd=str(rem_dir), check=True)
    finally:
        Path(props_file).unlink(missing_ok=True)


def mux_audio(video_in: Path, audio_in: Path | None, video_out: Path, ff: str):
    if not audio_in or not audio_in.exists():
        shutil.move(str(video_in), str(video_out))
        return
    subprocess.run([
        ff, "-y", "-i", str(video_in), "-i", str(audio_in),
        "-map", "0:v:0", "-map", "1:a:0",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-movflags", "+faststart", "-shortest", str(video_out),
    ], check=True, capture_output=True)
    video_in.unlink(missing_ok=True)


def main():
    p = argparse.ArgumentParser(description="Export full Motion Graphics Agency Delivery Pack")
    p.add_argument("--project", required=True)
    p.add_argument("--composition", default="MainReel")
    p.add_argument("--props", help="Path to props JSON (default: <project>/props.json)")
    p.add_argument("--alpha", action="store_true", help="Also render transparent overlay_alpha.webm")
    p.add_argument("--alpha-composition", help="Optional separate composition for alpha overlay")
    p.add_argument("--only", choices=("all", "clean", "preview", "alpha"), default="all")
    a = p.parse_args()

    root = Path(a.project).resolve()
    rem_dir = root / "remotion"
    renders = root / "renders"
    renders.mkdir(parents=True, exist_ok=True)
    ff = common.require_ffmpeg()

    props_path = Path(a.props).resolve() if a.props else root / "props.json"
    props = json.loads(props_path.read_text(encoding="utf-8"))
    meta = json.loads((root / "project.json").read_text(encoding="utf-8"))
    fps = int(props.get("fps") or meta.get("fps") or 60)
    total_frames = int(props.get("durationInFrames") or 900)
    duration_s = total_frames / fps

    master_wav = build_audio_stems(root, props, duration_s, fps, ff)

    if a.only in ("all", "clean"):
        clean_props = {**props, "showText": False, "transparentBg": False}
        raw_clean = renders / "_raw_clean.mp4"
        remotion_render(rem_dir, a.composition, raw_clean, clean_props, codec="h264", crf=16, image_format="png")
        mux_audio(raw_clean, master_wav, renders / "master_clean_no_text.mp4", ff)
        print(f"[OK] {renders / 'master_clean_no_text.mp4'}")

    if a.only in ("all", "preview"):
        prev_props = {**props, "showText": True, "transparentBg": False}
        raw_prev = renders / "_raw_preview.mp4"
        remotion_render(rem_dir, a.composition, raw_prev, prev_props, codec="h264", crf=16, image_format="png")
        mux_audio(raw_prev, master_wav, renders / "master_preview_with_text.mp4", ff)
        print(f"[OK] {renders / 'master_preview_with_text.mp4'}")

    if a.alpha or a.only == "alpha":
        alpha_props = {**props, "showText": False, "transparentBg": True}
        alpha_comp = a.alpha_composition or a.composition
        remotion_render(
            rem_dir, alpha_comp, renders / "overlay_alpha.webm", alpha_props,
            codec="vp9", crf=18, image_format="png", pixel_format="yuva420p",
        )
        print(f"[OK] {renders / 'overlay_alpha.webm'}")

    shutil.copy2(props_path, renders / "props.json")
    print(f"[DONE] Agency Delivery Pack ready in {renders}")


if __name__ == "__main__":
    main()
