#!/usr/bin/env python3
"""Offline regression tests. Real FFmpeg, synthetic media, in-memory transport, no credentials or network."""

from __future__ import annotations

import array
import base64
import contextlib
import copy
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.dont_write_bytecode = True
import edit
import reference_video as cli
from references import Plan, compile_shot
from shared import api, common, video

MUSE = "muse-video-2-reference-to-video"
SEED = "seedance-2-5-reference-to-video-basic"
WAN = "wan-2-7-reference-to-video"
KLING = "kling-o3-pro-reference-to-video"


def spec(**extra):
    return {
        "constraints": dict(
            {
                "durations": ["5s"],
                "resolutions": ["720p"],
                "aspect_ratios": ["16:9"],
                "audio": True,
                "audio_input": False,
                "audio_configurable": False,
            },
            **extra,
        )
    }


class TestReferenceVideo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)
        refs = cls.root / "refs"
        refs.mkdir()
        for label, color in (("tower", "green"), ("keeper", "red")):
            common.ffmpeg(["-f", "lavfi", "-i", f"color={color}:size=640x360", "-frames:v", "1", refs / f"{label}.png"])
        for label, length in (("voice", 3), ("surf", 8)):
            common.ffmpeg(["-f", "lavfi", "-i", f"sine=frequency=250:duration={length}", refs / f"{label}.wav"])
        for j in (1, 2):
            common.ffmpeg(
                [
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc2=s=320x180:r=24",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=720",
                    "-vf",
                    f"hue=h={j * 75}",
                    "-t",
                    5,
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    cls.root / f"generated{j}.mp4",
                ]
            )
        cls.template = common.load_json(Path(__file__).resolve().parents[1] / "templates/plan.json")
        cls.template["canvas"].update(width=320, height=180)
        cls.path = cls.root / "plan.json"

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def setUp(self):
        self.data = copy.deepcopy(self.template)
        self.data["id"] = self._testMethodName
        self.save()
        self.sent = []
        self.keys = set()
        self.faults = []
        self.transport = patch.object(api, "request", side_effect=self.mock)
        self.transport.start()
        self.addCleanup(self.transport.stop)

    def save(self):
        common.save_json(self.path, self.data)

    def mock(self, method, path, json_body=None, headers=None, **kw):
        def answer(data, charge=None):
            h = {"x-tokentide-charge-usd": charge} if charge else {}
            if isinstance(data, bytes):
                return api.Response(200, dict(h, **{"content-type": "video/mp4"}), data)
            return api.Response(200, dict(h, **{"content-type": "application/json"}), json.dumps(data).encode())

        if path == "/models?type=video":
            return answer({"data": [{"id": MUSE, "model_spec": spec()}]})
        if path == "/video/quote":
            self.assertEqual(set(json_body), {"model", "duration", "aspect_ratio", "resolution"})
            return answer({"quote": "0.5", "tokentide": {"charge_usd": "0.500000", "queue_open": True}})
        if path == "/video/queue":
            self.assertTrue(headers["Idempotency-Key"])
            self.assertGreaterEqual(float(headers["X-Tokentide-Max-Cost-USD"]), 0.50)
            self.assertNotIn("audio", json_body)
            self.assertLessEqual(len(json.dumps(json_body).encode()), api.MAX_BODY)
            # Like the API, only an accepted request takes its key, and its result is never replayed.
            fault = self.faults.pop(0) if self.faults else None
            if isinstance(fault, api.APIError):
                raise fault
            if headers["Idempotency-Key"] in self.keys:
                raise api.APIError(409, "Results are never replayed.", code="duplicate_request")
            self.keys.add(headers["Idempotency-Key"])
            self.sent.append(json_body)
            if fault == "cut":
                raise api.APIError(0, "Network error: connection reset.", uncertain=True)
            return answer({"model": MUSE, "queue_id": str(len(self.sent))}, "0.500000")
        if path == "/video/retrieve":
            self.assertIs(json_body["delete_media_on_completion"], False)
            idx = 2 if json_body["queue_id"] == "3" else 1
            return answer((self.root / f"generated{idx}.mp4").read_bytes())
        if path == "/video/complete":
            return answer({"success": True})
        raise AssertionError(path)

    def invoke(self, cmd, *args):
        with patch.object(sys, "argv", ["reference_video.py", cmd, str(self.path), *args]), contextlib.redirect_stdout(
            io.StringIO()
        ):
            if cmd == "poll":
                with self.assertRaises(SystemExit) as result:
                    cli.main()
                self.assertEqual(result.exception.code, 0)
            else:
                cli.main()

    def test_from_quote_to_continuous_master(self):
        self.data["shots"][0]["takes"] = 2
        self.save()
        self.invoke("check")
        self.invoke("quote")
        self.assertFalse(self.sent)
        with self.assertRaisesRegex(ValueError, "exceeds"):
            self.invoke("run", "--shot", "wide", "--approved-usd", "1")
        with self.assertRaisesRegex(ValueError, "select"):
            self.invoke("run", "--shot", "close", "--approved-usd", "1.5")
        for sid in ("wide", "close"):
            self.invoke("run", "--shot", sid, "--approved-usd", "1.5")
            self.invoke("run", "--shot", sid, "--approved-usd", "1.5")
            self.invoke("poll")
            with self.assertRaisesRegex(ValueError, "select"):
                self.invoke("render")
            self.invoke("select", "--shot", sid, "--review", "Test fixture")
        self.assertEqual(len(self.sent), 2)
        a, b = self.sent
        self.assertEqual(a["reference_image_urls"], b["reference_image_urls"][:2])
        self.assertNotIn("reference_audio_urls", a)
        self.assertEqual(len(b["reference_image_urls"]), 3)
        self.assertIn("@Audio1", b["prompt"])
        self.assertIn(self.data["shots"][0]["end_state"], b["prompt"])
        self.assertIn("Home", b["prompt"])
        self.assertNotIn("Home", a["prompt"])
        self.assertEqual(
            base64.b64decode(b["reference_audio_urls"][0].split(",")[1]), (self.root / "refs/voice.wav").read_bytes()
        )
        self.invoke("render")
        out = Plan(self.path).dir
        self.assertTrue((out / "qa/continuity_01.jpg").stat().st_size)
        report = common.load_json(out / "qa/master_motion/motion.json")
        cut = next(e for e in report["events"] if "cut" in e["reasons"])
        self.assertEqual(cut["frame"], 96)
        self.assertEqual(len(cut["frame_times"]), 6)
        self.assertEqual(cut["frame_times"][3], 4)
        self.assertTrue((out / "qa/master_motion" / cut["sheet"]).stat().st_size)
        self.assertNotIn("base64", (out / "logs/jobs.json").read_text())
        self.assertAlmostEqual(common.probe(out / "master.mp4")["duration"], 8, delta=0.05)
        self.invoke("run", "--shot", "wide", "--take", "2", "--approved-usd", "1.5")
        self.invoke("poll")
        self.invoke("select", "--shot", "wide", "--take", "2", "--review", "Changed exit pose")
        with self.assertRaisesRegex(ValueError, "handoff changed"):
            self.invoke("render")
        self.data["rules"]["world"] = "New wardrobe"
        self.save()
        with self.assertRaisesRegex(ValueError, "quote again"):
            self.invoke("render")

    def test_unanswered_submission_is_never_paid_twice(self):
        run = ("run", "--shot", "wide", "--take", "1", "--approved-usd", "1.5")
        jobs = Plan(self.path).log / "jobs.json"
        self.invoke("quote")
        # Refused before acceptance. Nothing is recorded and the same take can run again.
        self.faults = [api.APIError(503, "Sold out.", code="capacity_unavailable")]
        with self.assertRaises(api.APIError):
            self.invoke(*run)
        self.assertEqual(common.load_json(jobs)["jobs"], [])
        # The request never arrived. Running the take again sends its saved key and it is accepted once.
        self.faults = [api.APIError(0, "Network error: no route.", uncertain=True)]
        with self.assertRaisesRegex(SystemExit, "not confirmed"):
            self.invoke(*run)
        saved = common.load_json(jobs)["jobs"][0]
        self.assertEqual(saved["status"], "submitting")
        with self.assertRaisesRegex(ValueError, "shot and take again"):
            self.data["shots"][1]["carry"] = False
            self.invoke("run", "--shot", "close", "--approved-usd", "1.5")
        self.invoke(*run)
        self.assertEqual(self.keys, {saved["idempotency_key"]})
        self.invoke("poll")
        self.assertEqual(common.load_json(jobs)["jobs"][0]["status"], "done")

        # Accepted, but the answer was lost. It counts as spent and is never sent under another key.
        self.data["id"] += "_lost"
        self.save()
        jobs = Plan(self.path).log / "jobs.json"
        self.invoke("quote")
        self.faults = ["cut"]
        with self.assertRaisesRegex(SystemExit, "not confirmed"):
            self.invoke(*run)
        with patch.object(video, "DUPLICATE_WAITS", ()), self.assertRaisesRegex(SystemExit, "counts as spent"):
            self.invoke(*run)
        lost = common.load_json(jobs)["jobs"][0]
        self.assertEqual((lost["status"], len(self.sent)), ("lost", 2))
        self.assertGreaterEqual(cli.cost({"jobs": [lost]}), 0.5)
        self.invoke(*run)
        self.assertEqual(len(self.sent), 2)

        # A job an older version left without a time may be too old for its key, so it is not sent again.
        old = {k: v for k, v in lost.items() if k not in ("sent_at", "charge", "last_error")}
        common.save_json(jobs, {"jobs": [dict(old, status="submitting")], "selected": {}})
        with self.assertRaisesRegex(SystemExit, "could pay twice"):
            self.invoke(*run)
        self.assertEqual(len(self.sent), 2)

    def test_model_bindings(self):
        def build(mid, caps, **changes):
            self.data["model"] = mid
            self.data["shots"][1].update(changes, carry=False)
            self.save()
            return compile_shot(Plan(self.path), 1, caps)[0]

        body = build(SEED, spec(audio_configurable=True, audio_input=True))
        self.assertIn("<Audio 1>", body["prompt"])
        self.assertIn("<Image 2>", body["prompt"])
        self.assertTrue(body["audio"])
        self.assertEqual(body["bitrate_mode"], "high")
        self.assertIn("reference_audio_urls", build("wan-3-0-reference-to-video", spec()))
        with self.assertRaisesRegex(ValueError, "audio donor"):
            build("grok-imagine-reference-to-video-private", spec())
        self.data["assets"]["keeper"]["voice"] = "voice"
        body = build(WAN, spec(per_reference_audio=True, aspect_ratios=[]), refs=[])
        self.assertNotIn("aspect_ratio", body)
        self.assertIn("audio_url", body["image_references"][0])
        self.assertNotIn("audio_url", body["image_references"][1])
        with self.assertRaisesRegex(ValueError, "cannot pair"):
            build(MUSE, spec())
        del self.data["assets"]["keeper"]["voice"]
        del self.data["assets"]["voice"]
        self.data["assets"]["keeper"]["angles"] = ["refs/keeper.png"]
        body = build(KLING, spec())
        self.assertIn("frontal_image_url", body["elements"][0])
        self.assertIn("@Element1", body["prompt"])
        self.assertIn("scene_image_urls", body)
        del self.data["assets"]["keeper"]["angles"]
        self.data["assets"]["palette"] = {"source": "page 3 of brief.pdf", "role": "Amber key light."}
        self.data["anchors"] = ["palette"]
        body = build("wan-2-7-image-to-video", spec(), start="keeper", end="tower")
        self.assertIn("image_url", body)
        self.assertIn("end_image_url", body)
        self.assertIn("Amber key light.", body["prompt"])
        self.assertNotIn("brief.pdf", str(body))
        for key in ("start", "end"):
            del self.data["shots"][1][key]
        frames = [{"image": "keeper", "frame": 0}, {"image": "tower", "frame": 48}]
        body = build("test-image-to-video", spec(keyframes=True), keyframes=frames)
        self.assertEqual(body["keyframes"][1]["frame_index"], 48)
        frames[1]["frame"] = 0
        with self.assertRaisesRegex(ValueError, "indices"):
            build("test-image-to-video", spec(keyframes=True))

    def test_reject_video_and_unassigned_constraints(self):
        for field in ("video", "video_url", "reference_video_urls", "extra"):
            self.data["shots"][0][field] = ["clip.mp4"]
            self.save()
            with self.assertRaisesRegex(ValueError, "Unsupported fields"):
                self.invoke("quote")
            del self.data["shots"][0][field]
        shutil.copyfile(self.root / "generated1.mp4", self.root / "refs/fake.jpg")
        self.data["assets"]["keeper"]["image"] = "refs/fake.jpg"
        self.save()
        with self.assertRaisesRegex(ValueError, "single PNG"):
            self.invoke("quote")
        self.data["assets"]["keeper"]["image"] = "refs/keeper.png"
        self.data["assets"]["voice"]["audio"] = "generated1.mp4"
        self.save()
        with self.assertRaisesRegex(ValueError, "audio-only"):
            self.invoke("check")
        self.data["rules"]["unused"] = "Never cut away"
        self.save()
        with self.assertRaisesRegex(ValueError, "Unassigned"):
            self.invoke("check")
        self.assertFalse(self.sent)

    def test_dissolve_overlay_and_original_recording(self):
        self.data["tracks"][0].update(at=0.25)
        self.save()
        with self.assertRaisesRegex(ValueError, "cut off"):
            Plan(self.path)
        # Container includes encoder padding. The decoded recording exactly fits the edit.
        common.ffmpeg(["-i", self.root / "refs/surf.wav", "-c:a", "libmp3lame", self.root / "refs/surf.mp3"])
        self.data["assets"]["surf"]["audio"] = "refs/surf.mp3"
        self.data["tracks"] = [{"asset": "surf"}]
        self.data["shots"][1].update(dissolve=0.25, out=4.25)
        self.data["overlays"] = [{"asset": "keeper", "width": 64, "x": 10, "y": 10}]
        self.save()
        plan = Plan(self.path)
        self.assertEqual(plan.timeline[1]["start"], 3.75)
        plan.dir.mkdir(parents=True)
        edit.render(plan, [(self.root / f"generated{i}.mp4", False) for i in (1, 2)], {})
        self.assertTrue(common.probe(plan.dir / "master.mp4")["has_audio"])

        def samples(path):
            cmd = [
                common.require_ffmpeg(),
                "-loglevel",
                "error",
                "-i",
                str(path),
                "-vn",
                "-ac",
                "1",
                "-ar",
                "48000",
                "-f",
                "s16le",
                "-",
            ]
            return array.array("h", subprocess.check_output(cmd))

        original = samples(self.root / "refs/surf.mp3")
        rendered = samples(plan.dir / "master.mp4")
        # The input score should remain aligned before, during and after the edit, without the clip's 720 Hz tone.
        for sec in (1, 3.75, 4.5, 7):
            start = round(sec * 48000)
            a, b = [v[start : start + 12000] for v in (original, rendered)]
            self.assertEqual(len(a), len(b))
            correlation = (
                sum(x * b[i] for i, x in enumerate(a)) / (sum(x * x for x in a) * sum(y * y for y in b)) ** 0.5
            )
            self.assertGreater(correlation, 0.99)

    def test_audio_only_and_time_jump(self):
        self.data["assets"] = {"voice": self.data["assets"]["voice"]}
        self.data["tracks"] = []
        self.data["anchors"] = ["voice"]
        self.data["shots"][1].update(carry=False, refs=[], opening="Two weeks later at dawn.")
        self.data["model"] = "wan-2-7-text-to-video"
        self.save()
        body, native = compile_shot(Plan(self.path), 1, spec(audio_input=True))
        self.assertTrue(native)
        self.assertIn("audio_url", body)
        self.assertNotIn("reference_audio_urls", body)
        self.assertIn("Two weeks later", body["prompt"])
        self.assertNotIn(self.data["shots"][0]["end_state"], body["prompt"])

    def test_six_shot_mixed_cuts(self):
        self.data["tracks"] = []
        self.data["assets"].pop("surf")
        self.data["shots"] = [
            dict(self.data["shots"][0], id=f"s{i}", out=2.5, dissolve=d, beats=["line", "lift"], refs=["voice"])
            for i, d in enumerate([0, 0.5, 0, 0.5, 0.5, 0])
        ]
        self.save()
        plan = Plan(self.path)
        plan.dir.mkdir(parents=True)
        edit.render(plan, [(self.root / "generated1.mp4", False)] * 6, {})
        result = common.ffmpeg(["-i", plan.dir / "master.mp4", "-progress", "pipe:1", "-f", "null", "-"])
        self.assertEqual(int(re.findall(r"^frame=(\d+)", result.stdout, re.MULTILINE)[-1]), 324)
        events = common.load_json(plan.dir / "qa/master_motion/motion.json")["events"]
        self.assertEqual([e["frame"] for e in events if "blend" in e["reasons"]], [54, 162, 210])
        self.assertEqual([e["frame"] for e in events if "cut" in e["reasons"]], [108, 264])


if __name__ == "__main__":
    unittest.main(verbosity=2)
