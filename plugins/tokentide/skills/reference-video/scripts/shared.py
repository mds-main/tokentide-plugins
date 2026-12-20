"""Use the video libraries shipped in this plugin without a second copy or separate sign-in."""

import sys
from pathlib import Path

STUDIO = Path(__file__).resolve().parents[2] / "professional-video" / "scripts"
if not STUDIO.is_dir():
    sys.exit("Install the whole Tokentide plugin so its shared video scripts are available.")
sys.path.insert(0, str(STUDIO))
import apiclient as api
import assemble
import common
import qa
import video

__all__ = ["api", "assemble", "common", "qa", "video"]
