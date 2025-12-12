"""
Audio capture and playback components.
Handles microphone input and speaker output with low-latency interrupt support.
"""

import asyncio
import threading
from collections import deque
from typing import Optional, Callable
import logging
import numpy as np

logger = logging.getLogger(__name__)


class AudioCapture:
    """
    Captures audio from microphone in a separate thread.
    Uses circular buffer to prevent overflow.
    Integrates with VAD to emit SPEECH_STARTED/ENDED events.
    """

    def __init__(
        self,
        sample_rate: int = 16000,
        channels: int = 1,
        chunk_duration_ms: int = 30,
        buffer_duration_s: int = 30,
        event_callback: Optional[Callable] = None,
    ):
        self.sample_rate = sample_rate
        self.channels = channels
        self.chunk_duration_ms = chunk_duration_ms
        self.chunk_size = int(sample_rate * chunk_duration_ms / 1000)

        # Circular buffer for audio
        buffer_size = int(sample_rate * buffer_duration_s)
        self.buffer = deque(maxlen=buffer_size)
        self.buffer_lock = threading.Lock()

        # Audio stream
        self.stream = None
        self.is_running = False
        self.event_callback = event_callback

    def start(self):
        """Start capturing audio from microphone."""
        import sounddevice as sd

        self.is_running = True

        def audio_callback(indata, frames, time_info, status):
            """Called by sounddevice in separate thread."""
            if status:
                logger.warning(f"Audio capture status: {status}")

            # Convert to mono if needed and flatten
            audio_data = indata[:, 0] if self.channels == 1 and indata.shape[1] > 1 else indata.flatten()

            # Add to circular buffer
            with self.buffer_lock:
                self.buffer.extend(audio_data)

        self.stream = sd.InputStream(
            samplerate=self.sample_rate,
            channels=self.channels,
            callback=audio_callback,
            blocksize=self.chunk_size,
            dtype=np.float32,
        )
        self.stream.start()
        logger.info(f"Audio capture started: {self.sample_rate}Hz, {self.channels}ch, {self.chunk_duration_ms}ms chunks")

    def stop(self):
        """Stop capturing audio."""
        self.is_running = False
        if self.stream:
            self.stream.stop()
            self.stream.close()
            self.stream = None
        logger.info("Audio capture stopped")

    def get_audio_chunk(self, num_samples: int) -> Optional[np.ndarray]:
        """
        Get audio chunk from buffer.
        Returns None if not enough samples available.
        """
        with self.buffer_lock:
            if len(self.buffer) < num_samples:
                return None

            # Extract samples
            chunk = np.array([self.buffer.popleft() for _ in range(num_samples)], dtype=np.float32)
            return chunk

    def get_all_audio(self) -> np.ndarray:
        """Get all audio from buffer and clear it."""
        with self.buffer_lock:
            audio = np.array(list(self.buffer), dtype=np.float32)
            self.buffer.clear()
            return audio

    def clear_buffer(self):
        """Clear the audio buffer."""
        with self.buffer_lock:
            self.buffer.clear()


class AudioPlayback:
    """
    Plays audio to speaker with immediate stop capability.
    Uses small chunks for low-latency interruption.
    """

    def __init__(
        self,
        sample_rate: int = 22050,
        channels: int = 1,
        chunk_duration_ms: int = 50,
    ):
        self.sample_rate = sample_rate
        self.channels = channels
        self.chunk_duration_ms = chunk_duration_ms
        self.chunk_size = int(sample_rate * chunk_duration_ms / 1000)

        # Playback queue and control
        self.playback_queue: asyncio.Queue = asyncio.Queue()
        self.is_playing = False
        self.stop_flag = threading.Event()
        self.playback_task: Optional[asyncio.Task] = None

        # Audio stream
        self.stream = None
        self.current_audio: Optional[np.ndarray] = None
        self.audio_position = 0
        self.stream_lock = threading.Lock()

    def start(self):
        """Initialize audio playback stream."""
        import sounddevice as sd

        def audio_callback(outdata, frames, time_info, status):
            """Called by sounddevice in separate thread."""
            if status:
                logger.warning(f"Audio playback status: {status}")

            with self.stream_lock:
                # Check if we should stop
                if self.stop_flag.is_set() or self.current_audio is None:
                    outdata.fill(0)
                    return

                # Get audio data
                remaining = len(self.current_audio) - self.audio_position
                if remaining <= 0:
                    outdata.fill(0)
                    self.current_audio = None
                    self.audio_position = 0
                    return

                # Copy available audio
                n = min(frames, remaining)
                if self.channels == 1:
                    outdata[:n, 0] = self.current_audio[self.audio_position:self.audio_position + n]
                    if outdata.shape[1] > 1:
                        outdata[:n, 1] = outdata[:n, 0]
                else:
                    outdata[:n] = self.current_audio[self.audio_position:self.audio_position + n]

                # Fill remainder with silence
                if n < frames:
                    outdata[n:].fill(0)

                self.audio_position += n

        self.stream = sd.OutputStream(
            samplerate=self.sample_rate,
            channels=self.channels,
            callback=audio_callback,
            blocksize=self.chunk_size,
            dtype=np.float32,
        )
        self.stream.start()
        logger.info(f"Audio playback started: {self.sample_rate}Hz, {self.channels}ch, {self.chunk_duration_ms}ms chunks")

    def stop(self):
        """Stop playback stream."""
        if self.stream:
            self.stream.stop()
            self.stream.close()
            self.stream = None
        logger.info("Audio playback stopped")

    async def play_chunk(self, audio_data: np.ndarray):
        """Queue audio chunk for playback."""
        await self.playback_queue.put(audio_data)

    def stop_immediate(self):
        """
        Immediately stop playback and clear queue.
        This is the key method for low-latency interruption.
        """
        logger.info("Immediate playback stop requested")

        # Set stop flag
        self.stop_flag.set()

        # Clear current audio
        with self.stream_lock:
            self.current_audio = None
            self.audio_position = 0

        # Clear queue
        while not self.playback_queue.empty():
            try:
                self.playback_queue.get_nowait()
            except asyncio.QueueEmpty:
                break

        self.is_playing = False

    async def playback_loop(self, on_complete_callback: Optional[Callable] = None):
        """
        Main playback loop - processes audio chunks from queue.
        Runs as asyncio task.
        """
        logger.info("Playback loop started")

        while True:
            try:
                # Wait for audio chunk
                audio_chunk = await self.playback_queue.get()

                if audio_chunk is None:
                    # Sentinel value to stop loop
                    break

                # Reset stop flag
                self.stop_flag.clear()
                self.is_playing = True

                # Set current audio for callback
                with self.stream_lock:
                    self.current_audio = audio_chunk
                    self.audio_position = 0

                # Wait for playback to complete
                duration = len(audio_chunk) / self.sample_rate
                await asyncio.sleep(duration)

                # Chunk finished playing
                self.is_playing = False

                # Check if queue is empty (all chunks played)
                # Use a small delay to ensure queue has time to update
                await asyncio.sleep(0.01)
                if self.playback_queue.empty():
                    logger.debug("All audio chunks played, queue is empty")

                # Check if we were stopped
                if self.stop_flag.is_set():
                    logger.debug("Playback was interrupted")
                    continue

            except asyncio.CancelledError:
                logger.info("Playback loop cancelled")
                break
            except Exception as e:
                logger.error(f"Error in playback loop: {e}")

        self.is_playing = False
        logger.info("Playback loop stopped")

        if on_complete_callback:
            await on_complete_callback()

    def clear_queue(self):
        """Clear the playback queue without stopping current playback."""
        while not self.playback_queue.empty():
            try:
                self.playback_queue.get_nowait()
            except asyncio.QueueEmpty:
                break
