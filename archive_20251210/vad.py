"""
Voice Activity Detection (VAD) component.
Detects when user starts and stops speaking.
"""

import logging
from typing import Optional
import numpy as np

logger = logging.getLogger(__name__)


class VoiceActivityDetector:
    """
    Simple energy-based VAD with smoothing.
    In production, consider using WebRTC VAD or Silero VAD.
    """

    def __init__(
        self,
        sample_rate: int = 16000,
        frame_duration_ms: int = 30,
        energy_threshold: float = 0.01,
        speech_frames_threshold: int = 3,
        silence_frames_threshold: int = 10,
    ):
        """
        Args:
            sample_rate: Audio sample rate in Hz
            frame_duration_ms: Duration of each frame in milliseconds
            energy_threshold: Minimum energy to consider as speech
            speech_frames_threshold: Consecutive frames above threshold to trigger speech start
            silence_frames_threshold: Consecutive frames below threshold to trigger speech end
        """
        self.sample_rate = sample_rate
        self.frame_duration_ms = frame_duration_ms
        self.frame_size = int(sample_rate * frame_duration_ms / 1000)

        self.energy_threshold = energy_threshold
        self.speech_frames_threshold = speech_frames_threshold
        self.silence_frames_threshold = silence_frames_threshold

        # State tracking
        self.is_speech = False
        self.speech_frame_count = 0
        self.silence_frame_count = 0

    def process_frame(self, audio_frame: np.ndarray) -> Optional[bool]:
        """
        Process a single audio frame.

        Returns:
            True if speech started
            False if speech ended
            None if no state change
        """
        # Calculate RMS energy
        energy = np.sqrt(np.mean(audio_frame ** 2))

        # Determine if frame has speech
        has_speech = energy > self.energy_threshold

        if has_speech:
            self.speech_frame_count += 1
            self.silence_frame_count = 0
        else:
            self.silence_frame_count += 1
            self.speech_frame_count = 0

        # Check for state transitions
        if not self.is_speech and self.speech_frame_count >= self.speech_frames_threshold:
            # Speech started
            self.is_speech = True
            logger.debug(f"Speech started (energy: {energy:.4f})")
            return True

        elif self.is_speech and self.silence_frame_count >= self.silence_frames_threshold:
            # Speech ended
            self.is_speech = False
            logger.debug(f"Speech ended (energy: {energy:.4f})")
            return False

        return None

    def reset(self):
        """Reset VAD state."""
        self.is_speech = False
        self.speech_frame_count = 0
        self.silence_frame_count = 0


class WebRTCVAD:
    """
    WebRTC VAD wrapper for production use.
    Requires webrtcvad package.
    """

    def __init__(
        self,
        sample_rate: int = 16000,
        frame_duration_ms: int = 30,
        aggressiveness: int = 2,
        speech_frames_threshold: int = 3,
        silence_frames_threshold: int = 10,
    ):
        """
        Args:
            sample_rate: Must be 8000, 16000, 32000, or 48000
            frame_duration_ms: Must be 10, 20, or 30 ms
            aggressiveness: 0-3, higher is more aggressive filtering
            speech_frames_threshold: Consecutive frames to trigger speech start
            silence_frames_threshold: Consecutive frames to trigger speech end
        """
        try:
            import webrtcvad
        except ImportError:
            raise ImportError("webrtcvad package required. Install with: pip install webrtcvad")

        if sample_rate not in [8000, 16000, 32000, 48000]:
            raise ValueError("WebRTC VAD sample rate must be 8000, 16000, 32000, or 48000")

        if frame_duration_ms not in [10, 20, 30]:
            raise ValueError("WebRTC VAD frame duration must be 10, 20, or 30 ms")

        self.sample_rate = sample_rate
        self.frame_duration_ms = frame_duration_ms
        self.frame_size = int(sample_rate * frame_duration_ms / 1000)

        self.vad = webrtcvad.Vad(aggressiveness)
        self.speech_frames_threshold = speech_frames_threshold
        self.silence_frames_threshold = silence_frames_threshold

        # State tracking
        self.is_speech = False
        self.speech_frame_count = 0
        self.silence_frame_count = 0

    def process_frame(self, audio_frame: np.ndarray) -> Optional[bool]:
        """
        Process audio frame with WebRTC VAD.

        Args:
            audio_frame: Float32 audio data

        Returns:
            True if speech started
            False if speech ended
            None if no state change
        """
        # Convert float32 to int16 for WebRTC VAD
        audio_int16 = (audio_frame * 32767).astype(np.int16)

        # Ensure correct frame size
        if len(audio_int16) != self.frame_size:
            logger.warning(f"Frame size mismatch: {len(audio_int16)} vs {self.frame_size}")
            return None

        # Run VAD
        try:
            has_speech = self.vad.is_speech(audio_int16.tobytes(), self.sample_rate)
        except Exception as e:
            logger.error(f"WebRTC VAD error: {e}")
            return None

        # Update counters
        if has_speech:
            self.speech_frame_count += 1
            self.silence_frame_count = 0
        else:
            self.silence_frame_count += 1
            self.speech_frame_count = 0

        # Check for state transitions
        if not self.is_speech and self.speech_frame_count >= self.speech_frames_threshold:
            self.is_speech = True
            logger.debug("Speech started (WebRTC VAD)")
            return True

        elif self.is_speech and self.silence_frame_count >= self.silence_frames_threshold:
            self.is_speech = False
            logger.debug("Speech ended (WebRTC VAD)")
            return False

        return None

    def reset(self):
        """Reset VAD state."""
        self.is_speech = False
        self.speech_frame_count = 0
        self.silence_frame_count = 0
