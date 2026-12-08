"""The agent's DTLS client must still reach VideoSDK's SFU with a current OpenSSL.

Live 7 Dec 2026: the agent heard nothing. Its receive transport (where the agent is the DTLS
client) never finished the handshake, so no user audio reached VAD/STT; the send transport (agent
is DTLS server) worked, so the agent still spoke. Cause: `cryptography` 51 bundles OpenSSL 4.1,
whose DTLS client offers DTLS 1.3 with a post-quantum key share: a 1.6 kB ClientHello sent as one
datagram, which vsaiortc's handshake never completes (an in-process vsaiortc loopback stays
"connecting" forever too). With `cryptography` 50 (OpenSSL 4.0) the hello is 169 bytes, DTLS 1.2.
"""

from __future__ import annotations

import videosdk.plugins.ojin  # noqa: F401  (importing the plugin applies the fix)
from OpenSSL import SSL
from vsaiortc.rtcdtlstransport import SRTP_AES128_CM_SHA1_80, RTCCertificate

MAX_DATAGRAM = 1200  # what WebRTC stacks assume fits in one packet everywhere


def _ctx() -> SSL.Context:
    return RTCCertificate.generateCertificate()._create_ssl_context([SRTP_AES128_CM_SHA1_80])


def _drain(conn: SSL.Connection) -> list[bytes]:
    out = []
    while True:
        try:
            out.append(conn.bio_read(65535))
        except SSL.WantReadError:
            return out


def test_client_hello_fits_in_one_datagram():
    client = SSL.Connection(_ctx())
    client.set_connect_state()
    try:
        client.do_handshake()
    except SSL.WantReadError:
        pass
    datagrams = _drain(client)
    assert datagrams and all(len(d) <= MAX_DATAGRAM for d in datagrams), [len(d) for d in datagrams]


def test_handshake_negotiates_dtls_1_2():
    client, server = SSL.Connection(_ctx()), SSL.Connection(_ctx())
    client.set_connect_state()
    server.set_accept_state()
    done = {id(client): False, id(server): False}
    for _ in range(20):
        for me, peer in ((client, server), (server, client)):
            if not done[id(me)]:
                try:
                    me.do_handshake()
                    done[id(me)] = True
                except SSL.WantReadError:
                    pass
            for d in _drain(me):
                peer.bio_write(d)
        if all(done.values()):
            break
    assert all(done.values())
    assert client.get_protocol_version_name() == "DTLSv1.2"  # mediasoup speaks DTLS 1.2 only
