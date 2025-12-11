"""
Entry point for the streaming voice agent.
Uses Deepgram, Groq, and Cartesia for low-latency streaming.
"""

import asyncio
import logging
import signal
import sys
import os

from voice_agent_streaming import StreamingVoiceAgent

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
    """Configuration for the streaming voice agent."""

    def __init__(self):
        # Load from environment
        from dotenv import load_dotenv
        load_dotenv()

        # Streaming API keys (REQUIRED)
        self.DEEPGRAM_API_KEY = os.getenv("DEEPGRAM_API_KEY")
        self.GROQ_API_KEY = os.getenv("GROQ_API_KEY")
        self.CARTESIA_API_KEY = os.getenv("CARTESIA_API_KEY")

        # VAD configuration
        self.USE_WEBRTC_VAD = os.getenv("USE_WEBRTC_VAD", "true").lower() == "true"

    def validate(self):
        """Validate that required API keys are present."""
        missing = []

        if not self.DEEPGRAM_API_KEY:
            missing.append("DEEPGRAM_API_KEY")
        if not self.GROQ_API_KEY:
            missing.append("GROQ_API_KEY")
        if not self.CARTESIA_API_KEY:
            missing.append("CARTESIA_API_KEY")

        if missing:
            raise ValueError(
                f"Missing required API keys: {', '.join(missing)}\n"
                f"Please set them in your .env file or environment variables."
            )


async def main():
    """Main entry point for streaming voice agent."""
    logger.info("=" * 70)
    logger.info("Real-Time Interruptible Voice Agent (Streaming)")
    logger.info("=" * 70)
    logger.info("")
    logger.info("Architecture:")
    logger.info("  ASR: Deepgram Nova-2 (WebSocket streaming)")
    logger.info("  LLM: Groq Llama-3.1-70B (SSE streaming)")
    logger.info("  TTS: Cartesia Sonic (WebSocket streaming)")
    logger.info("  VAD: WebRTC (real-time speech detection)")
    logger.info("")
    logger.info("Expected latency:")
    logger.info("  ASR partial: 300-500ms")
    logger.info("  LLM first token: 50-150ms")
    logger.info("  TTS first chunk: 150-250ms")
    logger.info("  Interrupt: 50-150ms")
    logger.info("=" * 70)

    # Load and validate configuration
    try:
        config = Config()
        config.validate()
    except ValueError as e:
        logger.error(str(e))
        logger.info("\nTo get API keys:")
        logger.info("  - Deepgram: https://deepgram.com (free tier available)")
        logger.info("  - Groq: https://groq.com (free tier available)")
        logger.info("  - Cartesia: https://cartesia.ai (pay-as-you-go)")
        return

    # Create streaming agent
    agent = StreamingVoiceAgent(
        deepgram_api_key=config.DEEPGRAM_API_KEY,
        groq_api_key=config.GROQ_API_KEY,
        cartesia_api_key=config.CARTESIA_API_KEY,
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

        logger.info("-" * 70)
        logger.info("Voice agent is running. Speak to interact.")
        logger.info("The agent will interrupt immediately if you start speaking.")
        logger.info("Press Ctrl+C to stop.")
        logger.info("-" * 70)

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
