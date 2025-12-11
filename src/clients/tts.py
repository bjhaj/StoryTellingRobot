"""
Cartesia TTS client with WebSocket streaming.
Provides low-latency chunked audio output.
"""

import asyncio
import logging
import json
import base64
import time
from typing import AsyncIterator
import aiohttp
import numpy as np

from .base import CancellableTask

logger = logging.getLogger(__name__)


class CartesiaTTSClient(CancellableTask):
    """
    Cartesia Sonic streaming TTS client using WebSocket.
    Provides low-latency chunked audio output.
    """

    def __init__(
        self,
        api_key: str,
        voice_id: str = "a0e99841-438c-4a64-b679-ae501e7d6091",  # Conversational English
        model: str = "sonic-english",
        sample_rate: int = 22050,
        encoding: str = "pcm_s16le",
    ):
        super().__init__()
        self.api_key = api_key
        self.voice_id = voice_id
        self.model = model
        self.sample_rate = sample_rate
        self.encoding = encoding
        self.base_url = "wss://api.cartesia.ai/tts/websocket"

    async def synthesize_stream(self, text_stream: AsyncIterator[str]) -> AsyncIterator[np.ndarray]:
        """
        Synthesize text stream to audio chunks with streaming.

        Args:
            text_stream: Stream of text tokens

        Yields:
            Float32 audio chunks
        """
        if self.is_cancelled():
            raise asyncio.CancelledError("TTS task was cancelled")

        params = {
            "api_key": self.api_key,
            "cartesia_version": "2024-06-10",
        }

        url = f"{self.base_url}?" + "&".join(f"{k}={v}" for k, v in params.items())

        start_time = time.time()
        first_chunk_time = None

        try:
            async with aiohttp.ClientSession() as session:
                async with session.ws_connect(url) as ws:
                    self.set_websocket(ws)

                    # Accumulate text in buffer
                    text_buffer = ""
                    sentence_endings = {'.', '!', '?'}

                    async def send_text():
                        nonlocal text_buffer
                        token_count = 0
                        try:
                            async for token in text_stream:
                                if self.is_cancelled():
                                    logger.debug("TTS send_text cancelled")
                                    break

                                token_count += 1
                                text_buffer += token
                                logger.debug(f"TTS token #{token_count}: '{token}' (buffer: '{text_buffer}')")

                                # Send when we have a sentence
                                if any(text_buffer.strip().endswith(end) for end in sentence_endings):
                                    if text_buffer.strip():
                                        # Send synthesis request
                                        logger.info(f"TTS sending sentence: '{text_buffer.strip()}'")
                                        request = {
                                            "context_id": "voice-agent",
                                            "model_id": self.model,
                                            "transcript": text_buffer.strip(),
                                            "voice": {
                                                "mode": "id",
                                                "id": self.voice_id,
                                            },
                                            "output_format": {
                                                "container": "raw",
                                                "encoding": self.encoding,
                                                "sample_rate": self.sample_rate,
                                            },
                                        }
                                        await ws.send_json(request)
                                        text_buffer = ""

                            # Send remaining text
                            if text_buffer.strip():
                                logger.info(f"TTS sending final text: '{text_buffer.strip()}'")
                                request = {
                                    "context_id": "voice-agent",
                                    "model_id": self.model,
                                    "transcript": text_buffer.strip(),
                                    "voice": {
                                        "mode": "id",
                                        "id": self.voice_id,
                                    },
                                    "output_format": {
                                        "container": "raw",
                                        "encoding": self.encoding,
                                        "sample_rate": self.sample_rate,
                                    },
                                }
                                await ws.send_json(request)
                            else:
                                logger.warning(f"TTS stream ended with empty buffer (received {token_count} tokens)")

                        except Exception as e:
                            logger.error(f"Error sending text: {e}")

                    sender_task = asyncio.create_task(send_text())

                    # Receive audio chunks
                    async for msg in ws:
                        if self.is_cancelled():
                            break

                        if msg.type == aiohttp.WSMsgType.TEXT:
                            result = json.loads(msg.data)

                            # Check for audio data
                            if "data" in result and result.get("type") == "chunk":
                                audio_b64 = result["data"]
                                audio_bytes = base64.b64decode(audio_b64)

                                # Convert to numpy array
                                audio_int16 = np.frombuffer(audio_bytes, dtype=np.int16)
                                audio_float32 = audio_int16.astype(np.float32) / 32767.0

                                # Track first chunk latency
                                if first_chunk_time is None:
                                    first_chunk_time = time.time()
                                    latency = first_chunk_time - start_time
                                    logger.info(f"TTS first chunk latency: {latency:.3f}s")
                                    if latency > 0.3:
                                        logger.warning(f"TTS first chunk exceeded budget: {latency:.3f}s")

                                yield audio_float32

                            elif "done" in result and result["done"]:
                                logger.debug("TTS synthesis complete")
                                break

                        elif msg.type == aiohttp.WSMsgType.ERROR:
                            logger.error(f"WebSocket error: {ws.exception()}")
                            break

                    # Cancel sender task
                    sender_task.cancel()
                    await asyncio.gather(sender_task, return_exceptions=True)

        except asyncio.CancelledError:
            logger.info("TTS synthesis cancelled")
            raise
        except Exception as e:
            logger.error(f"TTS error: {e}")
            raise
