"""
Groq LLM client with ultra-low latency streaming.
Uses SSE (Server-Sent Events) for token streaming.
"""

import asyncio
import logging
import json
import time
from typing import AsyncIterator
import aiohttp

from .base import CancellableTask

logger = logging.getLogger(__name__)


class GroqLLMClient(CancellableTask):
    """
    Groq API client with ultra-low latency streaming.
    Uses SSE (Server-Sent Events) for token streaming.
    """

    def __init__(
        self,
        api_key: str,
        model: str = "llama-3.1-8b-instant",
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
