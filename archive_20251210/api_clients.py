"""
Cloud API clients for ASR, LLM, and TTS.
All clients support async streaming operations and cancellation.
Optimized for low-latency, real-time interruption.
"""

import asyncio
import logging
import json
import base64
from typing import AsyncIterator, Optional, Callable
import aiohttp
import numpy as np
import time

logger = logging.getLogger(__name__)


class CancellableTask:
    """Base class for cancellable async tasks."""

    def __init__(self):
        self._task: Optional[asyncio.Task] = None
        self._cancelled = False
        self._ws: Optional[aiohttp.ClientWebSocketResponse] = None

    def set_task(self, task: asyncio.Task):
        """Store reference to the running task."""
        self._task = task

    def set_websocket(self, ws: aiohttp.ClientWebSocketResponse):
        """Store reference to the WebSocket connection."""
        self._ws = ws

    def cancel(self):
        """Cancel the running task and close WebSocket if open."""
        self._cancelled = True

        # Close WebSocket for server-side cancellation
        if self._ws and not self._ws.closed:
            asyncio.create_task(self._ws.close())
            logger.debug(f"Closed WebSocket: {self.__class__.__name__}")

        # Cancel async task
        if self._task and not self._task.done():
            self._task.cancel()
            logger.debug(f"Cancelled task: {self.__class__.__name__}")

    def is_cancelled(self) -> bool:
        """Check if task was cancelled."""
        return self._cancelled

    def reset(self):
        """Reset cancellation state for reuse."""
        self._cancelled = False
        self._task = None
        self._ws = None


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
                            await ws.send_bytes(b'')
                        except Exception as e:
                            logger.error(f"Error sending audio: {e}")

                    sender_task = asyncio.create_task(send_audio())

                    # Receive transcription results
                    async for msg in ws:
                        if self.is_cancelled():
                            break

                        if msg.type == aiohttp.WSMsgType.TEXT:
                            result = json.loads(msg.data)

                            # Check for transcript
                            if "channel" in result:
                                alternatives = result["channel"]["alternatives"]
                                if alternatives:
                                    transcript = alternatives[0]["transcript"]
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


class GroqLLMClient(CancellableTask):
    """
    Groq API client with ultra-low latency streaming.
    Uses SSE (Server-Sent Events) for token streaming.
    """

    def __init__(
        self,
        api_key: str,
        model: str = "llama-3.1-70b-versatile",
        system_prompt: str = "You are a helpful voice assistant. Keep responses concise and natural for speech. Respond in 1-2 sentences.",
        max_tokens: int = 150,
        temperature: float = 0.7,
    ):
        super().__init__()
        self.api_key = api_key
        self.model = model
        self.system_prompt = system_prompt
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.conversation_history = []
        self.base_url = "https://api.groq.com/openai/v1/chat/completions"

    async def generate_stream(self, user_input: str) -> AsyncIterator[str]:
        """
        Generate streaming response from LLM.

        Args:
            user_input: User's text input

        Yields:
            Text tokens as they're generated
        """
        if self.is_cancelled():
            raise asyncio.CancelledError("LLM task was cancelled")

        # Add user message to history
        self.conversation_history.append({"role": "user", "content": user_input})

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": self.system_prompt},
                *self.conversation_history,
            ],
            "stream": True,
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
        }

        full_response = ""
        start_time = time.time()
        first_token_time = None

        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    self.base_url,
                    headers=headers,
                    json=payload,
                    timeout=aiohttp.ClientTimeout(total=10.0),
                ) as response:
                    if response.status != 200:
                        error_text = await response.text()
                        raise RuntimeError(f"LLM API error {response.status}: {error_text}")

                    # Read SSE stream
                    async for line in response.content:
                        if self.is_cancelled():
                            raise asyncio.CancelledError("LLM generation cancelled")

                        line = line.decode('utf-8').strip()

                        if not line or not line.startswith("data: "):
                            continue

                        if line == "data: [DONE]":
                            break

                        try:
                            data = json.loads(line[6:])  # Remove "data: " prefix

                            if "choices" in data and len(data["choices"]) > 0:
                                delta = data["choices"][0].get("delta", {})
                                token = delta.get("content", "")

                                if token:
                                    # Track first token latency
                                    if first_token_time is None:
                                        first_token_time = time.time()
                                        latency = first_token_time - start_time
                                        logger.info(f"LLM first token latency: {latency:.3f}s")
                                        if latency > 0.3:
                                            logger.warning(f"LLM first token exceeded budget: {latency:.3f}s")

                                    full_response += token
                                    yield token

                        except json.JSONDecodeError:
                            continue

                    # Add assistant response to history
                    if full_response:
                        self.conversation_history.append({"role": "assistant", "content": full_response})
                        logger.info(f"LLM response: {full_response}")

        except asyncio.CancelledError:
            logger.info("LLM generation cancelled")
            raise
        except Exception as e:
            logger.error(f"LLM error: {e}")
            raise

    def reset_conversation(self):
        """Clear conversation history."""
        self.conversation_history = []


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
                        try:
                            async for token in text_stream:
                                if self.is_cancelled():
                                    break

                                text_buffer += token

                                # Send when we have a sentence
                                if any(text_buffer.strip().endswith(end) for end in sentence_endings):
                                    if text_buffer.strip():
                                        # Send synthesis request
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


# Legacy clients for backwards compatibility (using old HTTP APIs)
# These are kept for fallback but should not be used for real-time systems

class LegacyASRClient(CancellableTask):
    """Legacy HTTP-based ASR (Whisper via HF). High latency, not recommended."""

    def __init__(self, api_url: str, api_key: Optional[str] = None, timeout: float = 5.0):
        super().__init__()
        self.api_url = api_url
        self.api_key = api_key
        self.timeout = timeout

    async def transcribe(self, audio_data: np.ndarray, sample_rate: int = 16000) -> str:
        """Transcribe audio to text (batch mode, high latency)."""
        logger.warning("Using legacy batch ASR - expect high latency")

        if self.is_cancelled():
            raise asyncio.CancelledError("ASR task was cancelled")

        try:
            import io
            import wave

            # Convert to WAV
            audio_int16 = (audio_data * 32767).astype(np.int16)
            wav_buffer = io.BytesIO()
            with wave.open(wav_buffer, 'wb') as wav_file:
                wav_file.setnchannels(1)
                wav_file.setsampwidth(2)
                wav_file.setframerate(sample_rate)
                wav_file.writeframes(audio_int16.tobytes())

            headers = {}
            if self.api_key:
                headers["Authorization"] = f"Bearer {self.api_key}"

            async with aiohttp.ClientSession() as session:
                async with session.post(
                    self.api_url,
                    headers=headers,
                    data=wav_buffer.getvalue(),
                    timeout=aiohttp.ClientTimeout(total=self.timeout),
                ) as response:
                    if response.status != 200:
                        error_text = await response.text()
                        raise RuntimeError(f"ASR API error {response.status}: {error_text}")

                    result = await response.json()
                    text = result.get("text", str(result))
                    logger.info(f"ASR transcription: {text}")
                    return text.strip()

        except asyncio.CancelledError:
            logger.info("ASR transcription cancelled")
            raise
        except Exception as e:
            logger.error(f"ASR error: {e}")
            raise
