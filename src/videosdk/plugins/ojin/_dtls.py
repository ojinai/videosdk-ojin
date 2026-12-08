"""Keep VideoSDK's WebRTC stack on DTLS 1.2, so the agent can hear people with a current OpenSSL.

VideoSDK's Python SDK uses ``vsaiortc`` (an aiortc fork), whose DTLS context is
``SSL.Context(SSL.DTLS_METHOD)`` with no version cap. ``cryptography`` 51 bundles OpenSSL 4.1,
whose DTLS client then offers DTLS 1.3 with a post-quantum key share: a 1,652-byte ClientHello
sent as one datagram (169 bytes with ``cryptography`` 50 / OpenSSL 4.0). vsaiortc's handshake
never completes with it. The agent is the DTLS *client* on its receive transport and the
server on its send transport, so the agent still speaks and shows video but never receives the
user's audio: no VAD, no STT, nothing in the logs. An in-process vsaiortc loopback reproduces it
(stays "connecting"). mediasoup, VideoSDK's SFU, only speaks DTLS 1.2 anyway.

This is not specific to the avatar; any VideoSDK agent in the same environment is deaf. The
plugin applies the cap on import because its users hit it first. Idempotent; never raises.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

DTLS1_2_VERSION = 0xFEFD  # OpenSSL's DTLS1_2_VERSION; pyOpenSSL does not export the constant

_PATCHED_FLAG = "_ojin_dtls12_cap"


def cap_vsaiortc_dtls_to_1_2() -> bool:
    """Make every vsaiortc DTLS context use at most DTLS 1.2. Returns True if the cap is in place."""
    try:
        from vsaiortc.rtcdtlstransport import RTCCertificate
    except Exception:  # vsaiortc absent or reorganised: nothing to fix here
        return False
    create = getattr(RTCCertificate, "_create_ssl_context", None)
    if create is None:
        logger.warning("vsaiortc has no RTCCertificate._create_ssl_context; DTLS 1.2 cap not applied")
        return False
    if getattr(create, _PATCHED_FLAG, False):
        return True

    def _create_ssl_context(self, *args, **kwargs):
        ctx = create(self, *args, **kwargs)
        try:
            ctx.set_max_proto_version(DTLS1_2_VERSION)
        except Exception:
            logger.warning("Could not cap DTLS at 1.2; the agent may not receive audio", exc_info=True)
        return ctx

    setattr(_create_ssl_context, _PATCHED_FLAG, True)
    _create_ssl_context.__wrapped__ = create  # type: ignore[attr-defined]
    RTCCertificate._create_ssl_context = _create_ssl_context
    return True
