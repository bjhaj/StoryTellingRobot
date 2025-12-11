"""
Deepgram ASR client with WebSocket streaming.
Provides partial results for low-latency interruption.
"""

import asyncio
import logging
import json
import time
from typing import AsyncIterator, Optional, Callable
import aiohttp
import numpy as np

from .base import CancellableTask

logger = logging.getLogger(__name__)


class DeepgramASRClient(CancellableTask):
    """
    Deepgram Streaming ASR client using WebSocket.
    Provides partial results for low-latency interruption.
    """

    def __init__(
        self,
        api_key: str,
        model: str = "nova-2",
        language: str = "en-US",
        sample_rate: int = 16000,
        interim_results: bool = True,
    ):
        super().__init__()
        self.api_key = api_key
        self.model = model
        self.language = language
        self.sample_rate = sample_rate
        self.interim_results = interim_results
        self.base_url = "wss://api.deepgram.com/v1/listen"

    async def transcribe_stream(
        self,
        audio_stream: AsyncIterator[np.ndarray],
        on_partial: Optional[Callable[[str, bool], None]] = None,
    ) -> str:
        """
        Transcribe streaming audio with partial results.

        Args:
            audio_stream: Stream of float32 audio chunks
            on_partial: Callback for partial results (text, is_final)

        Returns:
            Final transcript
        """
        if self.is_cancelled():
            raise asyncio.CancelledError("ASR task was cancelled")

        # Build WebSocket URL with parameters
        params = {
            "model": self.model,
            "language": self.language,
            "encoding": "linear16",
            "sample_rate": self.sample_rate,
            "interim_results": "true" if self.interim_results else "false",
            "endpointing": "true",  # Auto-detect utterance end
            "utterance_end_ms": "1000",
        }

        url = f"{self.base_url}?" + "&".join(f"{k}={v}" for k, v in params.items())
        headers = {"Authorization": f"Token {self.api_key}"}

        final_transcript = ""
        start_time = time.time()

        try:
            async with aiohttp.ClientSession() as session:
                async with session.ws_connect(url, headers=headers) as ws:
                    self.set_websocket(ws)

                    # Start audio sender task
                    async def send_audio():
                        try:
                            async for audio_chunk in audio_stream:
                                if self.is_cancelled():
                                    break

                                # Convert float32 to int16
                                audio_int16 = (audio_chunk * 32767).astype(np.int16)
                                await ws.send_bytes(audio_int16.tobytes())

                            # Send close message
                            if not self.is_cancelled():
                                await ws.send_bytes(b'')
                        except (ConnectionError, RuntimeError, AttributeError, TypeError) as e:
                            # Expected when stream is stopped/cancelled
                            # AttributeError/TypeError can occur from aiohttp internals during shutdown
                            logger.debug(f"Audio stream stopped: {e}")
                        except Exception as e:
                            logger.error(f"Unexpected error in send_audio: {e}", exc_info=True)

                    sender_task = asyncio.create_task(send_audio())

                    # Receive transcription results
                    async for msg in ws:
                        if self.is_cancelled():
                            break

                        if msg.type == aiohttp.WSMsgType.TEXT:
                            result = json.loads(msg.data)

                            # Deepgram response format validation
                            # Response can be: {"channel": {...}} or {"type": "..."}
                            if not isinstance(result, dict):
                                logger.debug(f"Unexpected result type: {type(result)}")
                                continue

                            # Skip metadata messages
                            if result.get("type") in ["Metadata", "SpeechStarted"]:
                                continue

                            # Check for transcript in channel results
                            if "channel" in result:
                                channel = result["channel"]
                                if "alternatives" in channel and channel["alternatives"]:
                                    alternatives = channel["alternatives"]
                                    transcript = alternatives[0].get("transcript", "")
                                    is_final = result.get("is_final", False)

                                    if transcript:
                                        # Emit latency warning if needed
                                        latency = time.time() - start_time
                                        if latency > 0.5:
                                            logger.warning(f"ASR latency: {latency:.2f}s")

                                        if on_partial:
                                            on_partial(transcript, is_final)

                                        if is_final:
                                            final_transcript = transcript
                                            logger.info(f"ASR final: {transcript}")

                        elif msg.type == aiohttp.WSMsgType.ERROR:
                            logger.error(f"WebSocket error: {ws.exception()}")
                            break

                    # Cancel sender task
                    sender_task.cancel()
                    await asyncio.gather(sender_task, return_exceptions=True)

                    return final_transcript

        except asyncio.CancelledError:
            logger.info("ASR transcription cancelled")
            raise
        except Exception as e:
            logger.error(f"ASR error: {e}")
            raise
