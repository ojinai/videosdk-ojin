"""Ojin avatar plugin for VideoSDK AI Agents.

from videosdk.plugins.ojin import OjinAvatar
pipeline = Pipeline(stt=..., llm=..., tts=..., avatar=OjinAvatar())
"""

from ._dtls import cap_vsaiortc_dtls_to_1_2
from .avatar import OjinAvatar, OjinAvatarError
from .tracks import OjinAudioTrack, OjinVideoTrack
from .version import __version__

cap_vsaiortc_dtls_to_1_2()  # without it the agent hears nothing with cryptography>=51 (see _dtls.py)

__all__ = ["OjinAudioTrack", "OjinAvatar", "OjinAvatarError", "OjinVideoTrack", "__version__"]
