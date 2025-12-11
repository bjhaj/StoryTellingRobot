"""
Entry point for the streaming voice agent.
Uses Deepgram, Groq, and Cartesia for low-latency streaming.
"""

import asyncio
import logging
import signal
import sys

from src.agents import StreamingVoiceAgent
from src.core.config import VoiceAgentConfig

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
        config = VoiceAgentConfig.from_env()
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
        deepgram_api_key=config.deepgram.api_key,
        groq_api_key=config.groq.api_key,
        cartesia_api_key=config.cartesia.api_key,
        use_webrtc_vad=config.vad.use_webrtc,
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
