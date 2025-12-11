"""
Entry point for the voice agent.
Loads configuration and starts the agent.
"""

import asyncio
import logging
import signal
import sys
from typing import Optional

from voice_agent import VoiceAgent

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler('voice_agent.log'),
    ]
)

logger = logging.getLogger(__name__)


class Config:
    """
    Configuration for the voice agent.
    In production, load from environment variables or config file.
    """

    # ASR Configuration
    ASR_API_URL = "https://api-inference.huggingface.co/models/openai/whisper-base"
    ASR_API_KEY = None  # Set via environment variable: HF_API_KEY
    ASR_TIMEOUT = 30.0

    # LLM Configuration
    LLM_API_URL = "https://api-inference.huggingface.co/models/meta-llama/Llama-3.2-3B-Instruct/v1/chat/completions"
    LLM_API_KEY = None  # Set via environment variable: HF_API_KEY
    LLM_TIMEOUT = 60.0
    LLM_SYSTEM_PROMPT = "You are a helpful voice assistant. Keep responses concise and natural for speech. Respond in 1-2 sentences."

    # TTS Configuration
    TTS_API_URL = "https://api-inference.huggingface.co/models/facebook/fastspeech2-en-ljspeech"
    TTS_API_KEY = None  # Set via environment variable: HF_API_KEY
    TTS_TIMEOUT = 30.0
    TTS_SAMPLE_RATE = 22050

    # VAD Configuration
    USE_WEBRTC_VAD = False  # Set to True to use WebRTC VAD (requires webrtcvad package)

    @classmethod
    def from_env(cls):
        """Load configuration from environment variables."""
        import os

        config = cls()

        # Load API keys from environment
        api_key = os.getenv("HF_API_KEY")
        if api_key:
            config.ASR_API_KEY = api_key
            config.LLM_API_KEY = api_key
            config.TTS_API_KEY = api_key

        # Override URLs if specified
        config.ASR_API_URL = os.getenv("ASR_API_URL", config.ASR_API_URL)
        config.LLM_API_URL = os.getenv("LLM_API_URL", config.LLM_API_URL)
        config.TTS_API_URL = os.getenv("TTS_API_URL", config.TTS_API_URL)

        # Override VAD setting
        config.USE_WEBRTC_VAD = os.getenv("USE_WEBRTC_VAD", "false").lower() == "true"

        return config


async def main():
    """Main entry point."""
    logger.info("=" * 60)
    logger.info("Real-Time Interruptible Voice Agent")
    logger.info("=" * 60)

    # Load configuration
    config = Config.from_env()

    # Check for API key
    if not config.ASR_API_KEY:
        logger.warning("No API key found. Set HF_API_KEY environment variable.")
        logger.warning("Running in demo mode with mock APIs (will fail on actual calls).")

    # Create agent configuration
    asr_config = {
        "api_url": config.ASR_API_URL,
        "api_key": config.ASR_API_KEY,
        "timeout": config.ASR_TIMEOUT,
    }

    llm_config = {
        "api_url": config.LLM_API_URL,
        "api_key": config.LLM_API_KEY,
        "timeout": config.LLM_TIMEOUT,
        "system_prompt": config.LLM_SYSTEM_PROMPT,
    }

    tts_config = {
        "api_url": config.TTS_API_URL,
        "api_key": config.TTS_API_KEY,
        "timeout": config.TTS_TIMEOUT,
        "sample_rate": config.TTS_SAMPLE_RATE,
    }

    # Create agent
    agent = VoiceAgent(
        asr_config=asr_config,
        llm_config=llm_config,
        tts_config=tts_config,
        use_webrtc_vad=config.USE_WEBRTC_VAD,
    )

    # Setup signal handlers for graceful shutdown
    shutdown_event = asyncio.Event()

    def signal_handler(sig, frame):
        logger.info(f"Received signal {sig}, shutting down...")
        shutdown_event.set()

    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    try:
        # Start agent
        await agent.start()

        logger.info("-" * 60)
        logger.info("Voice agent is running. Speak to interact.")
        logger.info("Press Ctrl+C to stop.")
        logger.info("-" * 60)

        # Wait for shutdown signal
        await shutdown_event.wait()

    except Exception as e:
        logger.error(f"Fatal error: {e}", exc_info=True)

    finally:
        # Stop agent
        await agent.stop()
        logger.info("Voice agent shut down successfully.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Interrupted by user")
        sys.exit(0)
