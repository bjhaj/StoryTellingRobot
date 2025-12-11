"""
Configuration management for the voice agent.
Loads settings from environment variables.
"""

from dataclasses import dataclass
from typing import Optional
import os
from dotenv import load_dotenv


@dataclass
class DeepgramConfig:
    """Configuration for Deepgram ASR."""
    api_key: str
    model: str = "nova-2"
    language: str = "en-US"
    sample_rate: int = 16000
    interim_results: bool = True


@dataclass
class GroqConfig:
    """Configuration for Groq LLM."""
    api_key: str
    model: str = "llama-3.1-70b-versatile"
    system_prompt: str = "You are a helpful voice assistant. Keep responses concise and natural for speech. Respond in 1-2 sentences."
    max_tokens: int = 150
    temperature: float = 0.7


@dataclass
class CartesiaConfig:
    """Configuration for Cartesia TTS."""
    api_key: str
    voice_id: str = "a0e99841-438c-4a64-b679-ae501e7d6091"  # Conversational English
    model: str = "sonic-english"
    sample_rate: int = 22050
    encoding: str = "pcm_s16le"


@dataclass
class AudioConfig:
    """Configuration for audio I/O."""
    input_sample_rate: int = 16000
    output_sample_rate: int = 22050
    input_channels: int = 1
    output_channels: int = 1
    chunk_duration_ms: int = 30
    playback_chunk_ms: int = 50


@dataclass
class VADConfig:
    """Configuration for Voice Activity Detection."""
    use_webrtc: bool = True
    sample_rate: int = 16000
    frame_duration_ms: int = 20
    aggressiveness: int = 2  # 0-3, higher = more aggressive
    speech_frames_threshold: int = 3
    silence_frames_threshold: int = 10
    energy_threshold: float = 0.01  # For energy-based VAD


@dataclass
class LatencyBudgets:
    """Latency budgets for each pipeline stage (in seconds)."""
    asr_partial: float = 0.5
    llm_first_token: float = 0.3
    tts_first_chunk: float = 0.3
    interrupt_response: float = 0.15


@dataclass
class VoiceAgentConfig:
    """Complete configuration for the voice agent."""
    deepgram: DeepgramConfig
    groq: GroqConfig
    cartesia: CartesiaConfig
    audio: AudioConfig
    vad: VADConfig
    latency_budgets: LatencyBudgets

    @classmethod
    def from_env(cls, env_file: Optional[str] = None) -> "VoiceAgentConfig":
        """
        Load configuration from environment variables.

        Args:
            env_file: Path to .env file. If None, uses default .env in current directory.

        Returns:
            VoiceAgentConfig instance

        Raises:
            ValueError: If required API keys are missing
        """
        load_dotenv(dotenv_path=env_file)

        # Load API keys
        deepgram_key = os.getenv("DEEPGRAM_API_KEY")
        groq_key = os.getenv("GROQ_API_KEY")
        cartesia_key = os.getenv("CARTESIA_API_KEY")

        # Validate required keys
        missing = []
        if not deepgram_key:
            missing.append("DEEPGRAM_API_KEY")
        if not groq_key:
            missing.append("GROQ_API_KEY")
        if not cartesia_key:
            missing.append("CARTESIA_API_KEY")

        if missing:
            raise ValueError(
                f"Missing required API keys: {', '.join(missing)}\n"
                f"Please set them in your .env file or environment variables."
            )

        # Load optional settings
        use_webrtc = os.getenv("USE_WEBRTC_VAD", "true").lower() == "true"

        return cls(
            deepgram=DeepgramConfig(api_key=deepgram_key),
            groq=GroqConfig(api_key=groq_key),
            cartesia=CartesiaConfig(api_key=cartesia_key),
            audio=AudioConfig(),
            vad=VADConfig(use_webrtc=use_webrtc),
            latency_budgets=LatencyBudgets(),
        )

    def validate(self) -> None:
        """Validate configuration settings."""
        # Validate sample rates match
        if self.deepgram.sample_rate != self.audio.input_sample_rate:
            raise ValueError(
                f"Deepgram sample rate ({self.deepgram.sample_rate}) must match "
                f"audio input sample rate ({self.audio.input_sample_rate})"
            )

        if self.cartesia.sample_rate != self.audio.output_sample_rate:
            raise ValueError(
                f"Cartesia sample rate ({self.cartesia.sample_rate}) must match "
                f"audio output sample rate ({self.audio.output_sample_rate})"
            )

        # Validate VAD settings
        if self.vad.use_webrtc and self.vad.frame_duration_ms not in [10, 20, 30]:
            raise ValueError("WebRTC VAD frame duration must be 10, 20, or 30 ms")

        if self.vad.aggressiveness not in [0, 1, 2, 3]:
            raise ValueError("VAD aggressiveness must be 0-3")
