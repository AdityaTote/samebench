import asyncio
import os

import pytest
from aiortc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription
from pipecat.transports.smallwebrtc.connection import SmallWebRTCConnection

from src.agent.processors.speech import normalize_speech


async def test_speech_normalization():
    assert (
        await normalize_speech("TTL is a cache setting. [source:1]", "sentence")
        == "T T L is a cache setting. "
    )


@pytest.mark.integration
async def test_sdk_offer_answer():
    if not os.getenv("TUTOR_TEST_WEBRTC"):
        pytest.skip("Requires local UDP networking")
    browser = RTCPeerConnection(RTCConfiguration(iceServers=[]))
    server = SmallWebRTCConnection(ice_servers=[])
    try:
        browser.addTransceiver("audio", direction="sendrecv")
        channel = browser.createDataChannel("data")
        open_event = asyncio.Event()

        @channel.on("open")
        def opened():
            open_event.set()

        offer = await browser.createOffer()
        await browser.setLocalDescription(offer)
        assert browser.localDescription is not None
        await server.initialize(browser.localDescription.sdp, "offer")
        answer = server.get_answer()
        assert answer is not None and answer["type"] == "answer" and answer["pc_id"]
        await browser.setRemoteDescription(
            RTCSessionDescription(sdp=answer["sdp"], type=answer["type"])
        )
        async with asyncio.timeout(15):
            await open_event.wait()
    finally:
        await browser.close()
        await server.disconnect()
