"""The agent's video encoder must start at a usable bitrate, not vsaiortc's 500 kbit/s."""

from __future__ import annotations

import pytest
from videosdk.plugins.ojin import OjinAvatar
from videosdk.plugins.ojin._video import DEFAULT_VIDEO_BITRATE_KBPS, set_video_bitrate
from vsaiortc.codecs import h264, vpx

NAMES = ("DEFAULT_BITRATE", "MIN_BITRATE", "MAX_BITRATE")


@pytest.fixture(autouse=True)
def restore_codec_limits():
    saved = {(m, n): getattr(m, n) for m in (vpx, h264) for n in NAMES if hasattr(m, n)}
    yield
    for (m, n), v in saved.items():
        setattr(m, n, v)


def test_default_is_2_5_mbit():
    assert DEFAULT_VIDEO_BITRATE_KBPS == 2500
    assert OjinAvatar(api_key="k", config_id="c")._video_bitrate_kbps == 2500


def test_set_video_bitrate_moves_the_whole_vp8_range():
    assert set_video_bitrate(2500) is True
    assert (vpx.DEFAULT_BITRATE, vpx.MIN_BITRATE, vpx.MAX_BITRATE) == (2_500_000, 250_000, 2_500_000)


def test_set_video_bitrate_also_covers_h264():
    h264_min = min(h264.MIN_BITRATE, 300_000)
    set_video_bitrate(3000)
    assert (h264.DEFAULT_BITRATE, h264.MIN_BITRATE, h264.MAX_BITRATE) == (3_000_000, h264_min, 3_000_000)


@pytest.mark.parametrize("off", [0, None])
def test_zero_or_none_leaves_library_defaults(off):
    before = (vpx.DEFAULT_BITRATE, vpx.MIN_BITRATE, vpx.MAX_BITRATE)
    assert set_video_bitrate(off) is False
    assert (vpx.DEFAULT_BITRATE, vpx.MIN_BITRATE, vpx.MAX_BITRATE) == before


def test_negative_bitrate_is_rejected():
    with pytest.raises(ValueError):
        set_video_bitrate(-1)
    with pytest.raises(ValueError):
        OjinAvatar(api_key="k", config_id="c", video_bitrate_kbps=-5)


async def test_connect_applies_the_setting(make_client):
    a = OjinAvatar(api_key="k", config_id="c", client_factory=make_client, video_bitrate_kbps=1800)
    await a.connect()
    assert vpx.DEFAULT_BITRATE == 1_800_000
    await a.aclose()


async def test_connect_with_zero_keeps_library_defaults(make_client):
    before = vpx.DEFAULT_BITRATE
    a = OjinAvatar(api_key="k", config_id="c", client_factory=make_client, video_bitrate_kbps=0)
    await a.connect()
    assert vpx.DEFAULT_BITRATE == before
    await a.aclose()


def test_minimum_stays_low_so_the_encoder_can_back_off():
    set_video_bitrate(2500)
    assert vpx.MIN_BITRATE <= 300_000 < vpx.DEFAULT_BITRATE


def test_minimum_never_exceeds_a_small_target():
    set_video_bitrate(200)
    assert vpx.MIN_BITRATE <= 200_000 and vpx.MAX_BITRATE == 200_000
