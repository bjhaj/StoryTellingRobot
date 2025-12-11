#!/usr/bin/env python3
"""
Basic usage example for the voice agent.
Demonstrates minimal setup and configuration.
"""

import asyncio
import logging
import sys

# Add parent directory to path for imports
sys.path.insert(0, '..')

from src.agents import StreamingVoiceAgent
from src.core.config import VoiceAgentConfig

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)

async def main():
    """Basic voice agent example."""
    print("🎤 Basic Voice Agent Example\n")
    
    # Load configuration from .env file
    config = VoiceAgentConfig.from_env()
    
    # Create agent
    agent = StreamingVoiceAgent(
        deepgram_api_key=config.deepgram.api_key,
        groq_api_key=config.groq.api_key,
        cartesia_api_key=config.cartesia.api_key,
        use_webrtc_vad=True,
    )
    
    # Start agent
    await agent.start()
    
    print("Agent running. Speak to interact.")
    print("Press Ctrl+C to stop.\n")
    
    # Run until interrupted
    try:
        await asyncio.Event().wait()
    except KeyboardInterrupt:
        print("\nStopping...")
    finally:
        await agent.stop()

if __name__ == "__main__":
    asyncio.run(main())
