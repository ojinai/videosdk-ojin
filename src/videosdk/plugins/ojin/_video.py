"""Video encoder bitrate for the agent's published picture.

VideoSDK agents publish the avatar through vsaiortc, whose VP8 (and H.264) encoder is constant-bitrate:
it starts at 500 kbit/s and receiver feedback then moves it only inside 250 kbit/s to 1.5 Mbit/s. A talking
face is the hardest content for that budget, so at the start of every reply the picture is soft (measured
11 Dec 2026: quantiser 92 at speech start, 17 to 27 once the encoder had caught up). Raising the start and
the maximum makes the track start at the target rate; the minimum is left low so it can still adapt down.
The limits are module globals of vsaiortc, so this is process-wide.
"""

from __future__ import annotations

import importlib
import logging

logger = logging.getLogger(__name__)

# 2.5 Mbit/s: a 768x1280 talking face at 25 fps looked clean at this rate; the old start was 0.5 Mbit/s.
DEFAULT_VIDEO_BITRATE_KBPS = 2500
MAX_MIN_BITRATE = 300_000  # the encoder may always adapt down to at most this
_CODEC_MODULES = ("vsaiortc.codecs.vpx", "vsaiortc.codecs.h264")


def set_video_bitrate(kbps: int | None) -> bool:
    """Make vsaiortc's encoders start at ``kbps`` and allow up to ``kbps``.

    The minimum stays low (the library's own, or 300 kbit/s if that is lower), so congestion control can still
    back off on a weaker connection: a high minimum would keep sending more than the link carries.

    ``None`` or 0 leaves the library defaults untouched. Returns True if at least one encoder was set.
    """
    if not kbps:
        return False
    if kbps < 0:
        raise ValueError("video_bitrate_kbps must be >= 0")
    bps = int(kbps) * 1000
    applied = False
    for name in _CODEC_MODULES:
        try:
            mod = importlib.import_module(name)
        except ImportError:
            continue
        if not all(hasattr(mod, attr) for attr in ("DEFAULT_BITRATE", "MIN_BITRATE", "MAX_BITRATE")):
            logger.warning("Ojin: %s has no bitrate limits; leaving its encoder alone", name)
            continue
        mod.DEFAULT_BITRATE = bps
        mod.MIN_BITRATE = min(mod.MIN_BITRATE, MAX_MIN_BITRATE, bps)
        mod.MAX_BITRATE = bps
        applied = True
    return applied
