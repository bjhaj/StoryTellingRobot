"""
State machine for the voice agent.
Enforces deterministic state transitions based on events.
"""

from enum import Enum, auto
from dataclasses import dataclass
from typing import Optional, Set
import logging

from events import Event, EventType

logger = logging.getLogger(__name__)


class AgentState(Enum):
    """All possible states in the voice agent state machine."""
    IDLE = auto()
    LISTENING = auto()
    PROCESSING_SPEECH = auto()
    THINKING = auto()
    SPEAKING = auto()
    INTERRUPTED = auto()


@dataclass
class StateTransition:
    """Represents a state transition."""
    from_state: AgentState
    to_state: AgentState
    event_type: EventType
    guard: Optional[callable] = None  # Optional condition to check


class StateMachine:
    """
    Deterministic state machine for the voice agent.
    Single source of truth for agent state.
    """

    def __init__(self):
        self._current_state = AgentState.IDLE
        self._current_sequence_id: Optional[str] = None
        self._transitions = self._build_transition_table()

    def _build_transition_table(self) -> dict:
        """
        Build the state transition table.
        Maps (current_state, event_type) -> new_state
        """
        transitions = {
            # Normal flow
            (AgentState.IDLE, EventType.SPEECH_STARTED): AgentState.LISTENING,
            (AgentState.LISTENING, EventType.SPEECH_ENDED): AgentState.PROCESSING_SPEECH,
            (AgentState.PROCESSING_SPEECH, EventType.ASR_COMPLETE): AgentState.THINKING,
            (AgentState.THINKING, EventType.TTS_CHUNK): AgentState.SPEAKING,
            (AgentState.SPEAKING, EventType.PLAYBACK_DONE): AgentState.IDLE,

            # Interrupt handling - can interrupt from any state
            (AgentState.LISTENING, EventType.INTERRUPT): AgentState.INTERRUPTED,
            (AgentState.PROCESSING_SPEECH, EventType.INTERRUPT): AgentState.INTERRUPTED,
            (AgentState.THINKING, EventType.INTERRUPT): AgentState.INTERRUPTED,
            (AgentState.SPEAKING, EventType.INTERRUPT): AgentState.INTERRUPTED,

            # Recovery from interrupt
            (AgentState.INTERRUPTED, EventType.SPEECH_STARTED): AgentState.LISTENING,

            # Error handling - return to idle
            (AgentState.LISTENING, EventType.ERROR): AgentState.IDLE,
            (AgentState.PROCESSING_SPEECH, EventType.ERROR): AgentState.IDLE,
            (AgentState.THINKING, EventType.ERROR): AgentState.IDLE,
            (AgentState.SPEAKING, EventType.ERROR): AgentState.IDLE,
            (AgentState.INTERRUPTED, EventType.ERROR): AgentState.IDLE,

            # Allow transition from INTERRUPTED to IDLE on timeout/cleanup
            (AgentState.INTERRUPTED, EventType.PLAYBACK_DONE): AgentState.IDLE,
        }

        return transitions

    @property
    def current_state(self) -> AgentState:
        """Get current state."""
        return self._current_state

    @property
    def current_sequence_id(self) -> Optional[str]:
        """Get current sequence ID."""
        return self._current_sequence_id

    def can_transition(self, event: Event) -> bool:
        """
        Check if a transition is valid for the given event.
        Includes sequence ID validation to prevent race conditions.
        """
        # Check if transition exists in table
        key = (self._current_state, event.type)
        if key not in self._transitions:
            return False

        # Validate sequence ID if event has one
        if event.sequence_id and self._current_sequence_id:
            # Allow INTERRUPT and ERROR events regardless of sequence ID
            if event.type in [EventType.INTERRUPT, EventType.ERROR, EventType.SHUTDOWN]:
                return True
            # Otherwise, sequence ID must match
            if event.sequence_id != self._current_sequence_id:
                logger.warning(
                    f"Ignoring stale event {event.type} with sequence_id={event.sequence_id}, "
                    f"current={self._current_sequence_id}"
                )
                return False

        return True

    def transition(self, event: Event) -> bool:
        """
        Attempt to transition to a new state based on event.
        Returns True if transition occurred, False otherwise.
        """
        if not self.can_transition(event):
            logger.debug(
                f"No valid transition from {self._current_state} on {event.type}"
            )
            return False

        old_state = self._current_state
        new_state = self._transitions[(self._current_state, event.type)]

        self._current_state = new_state

        # Update sequence ID on new conversation
        if event.type == EventType.SPEECH_STARTED and event.sequence_id:
            self._current_sequence_id = event.sequence_id

        # Clear sequence ID when returning to IDLE
        if new_state == AgentState.IDLE:
            self._current_sequence_id = None

        logger.info(
            f"State transition: {old_state.name} -> {new_state.name} "
            f"(event: {event.type.name}, seq: {event.sequence_id})"
        )

        return True

    def reset(self) -> None:
        """Reset to initial state."""
        self._current_state = AgentState.IDLE
        self._current_sequence_id = None
        logger.info("State machine reset to IDLE")

    def is_interruptible(self) -> bool:
        """
        Check if current state can be interrupted.
        Used by components to determine if they should respond to INTERRUPT.
        """
        return self._current_state in [
            AgentState.LISTENING,
            AgentState.PROCESSING_SPEECH,
            AgentState.THINKING,
            AgentState.SPEAKING,
        ]

    def requires_cancellation(self, old_state: AgentState) -> Set[str]:
        """
        Determine which components need cancellation when transitioning from old_state to INTERRUPTED.
        Returns set of component names to cancel.
        """
        cancellations = set()

        if old_state == AgentState.PROCESSING_SPEECH:
            cancellations.add("asr")
        elif old_state == AgentState.THINKING:
            cancellations.add("llm")
            cancellations.add("tts")
        elif old_state == AgentState.SPEAKING:
            cancellations.add("tts")
            cancellations.add("playback")

        return cancellations
