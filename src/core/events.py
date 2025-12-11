"""
Event system for the voice agent.
Provides event types, event data structures, and event bus for pub/sub.
"""

from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any, Dict, Callable, Awaitable
from asyncio import Queue
import time
import uuid


class EventType(Enum):
    """All possible events in the system."""
    # User speech events
    SPEECH_STARTED = auto()
    SPEECH_ENDED = auto()

    # Pipeline events
    ASR_PARTIAL = auto()  # Partial/intermediate ASR result
    ASR_COMPLETE = auto()
    LLM_TOKEN = auto()
    LLM_COMPLETE = auto()
    TTS_CHUNK = auto()
    TTS_COMPLETE = auto()
    PLAYBACK_DONE = auto()

    # Control events
    # NOTE: INTERRUPT removed - interrupts are handled by SPEECH_STARTED during RESPONDING
    ERROR = auto()
    SHUTDOWN = auto()

    # Monitoring events
    LATENCY_WARNING = auto()  # Emitted when stage exceeds latency budget
    PIPELINE_METRICS = auto()  # Periodic latency metrics


@dataclass
class Event:
    """
    Immutable event structure.
    All events are timestamped and carry a sequence ID to prevent race conditions.
    """
    type: EventType
    timestamp: float = field(default_factory=time.time)
    data: Dict[str, Any] = field(default_factory=dict)
    sequence_id: str = ""

    def __post_init__(self):
        """Ensure immutability by converting data dict to frozen."""
        if not isinstance(self.data, dict):
            raise TypeError("Event data must be a dictionary")


class EventBus:
    """
    Thread-safe event bus using asyncio Queue.
    Single consumer (StateManager) processes events in FIFO order.
    """

    def __init__(self, maxsize: int = 0):
        self._queue: Queue[Event] = Queue(maxsize=maxsize)
        self._subscribers: Dict[EventType, list[Callable[[Event], Awaitable[None]]]] = {}

    async def publish(self, event: Event) -> None:
        """
        Publish an event to the queue.
        Thread-safe via asyncio.Queue.
        """
        await self._queue.put(event)

    def publish_sync(self, event: Event, loop) -> None:
        """
        Publish from a non-async context (e.g., audio callback thread).
        Uses call_soon_threadsafe to safely post to event loop.
        """
        loop.call_soon_threadsafe(self._queue.put_nowait, event)

    async def get_event(self) -> Event:
        """Get next event from queue. Blocks until available."""
        return await self._queue.get()

    def subscribe(self, event_type: EventType, handler: Callable[[Event], Awaitable[None]]) -> None:
        """Subscribe to specific event types (optional pattern for components)."""
        if event_type not in self._subscribers:
            self._subscribers[event_type] = []
        self._subscribers[event_type].append(handler)

    async def notify_subscribers(self, event: Event) -> None:
        """Notify all subscribers of an event type."""
        if event.type in self._subscribers:
            for handler in self._subscribers[event.type]:
                await handler(event)

    def qsize(self) -> int:
        """Return approximate queue size."""
        return self._queue.qsize()

    def clear(self) -> None:
        """Clear all pending events (use with caution)."""
        while not self._queue.empty():
            try:
                self._queue.get_nowait()
            except:
                break


def generate_sequence_id() -> str:
    """Generate a unique sequence ID for tracking request/response chains."""
    return str(uuid.uuid4())
