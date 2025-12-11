"""
Base class for cancellable async tasks.
All API clients inherit from this to support interruption.
"""

import asyncio
import logging
from typing import Optional
import aiohttp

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
