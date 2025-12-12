"""
State machine for the voice agent.
Enforces deterministic state transitions based on events.
"""

from enum import Enum, auto
from dataclasses import dataclass
from typing import Optional
import logging

from src.core.events import Event, EventType

logger = logging.getLogger(__name__)


class AgentState(Enum):
    """
    All possible states in the voice agent state machine.
    Minimal design: states represent WHAT the agent is doing.
    """
    IDLE = auto()        # Waiting for user input
    LISTENING = auto()   # Processing user speech (ASR active)
    RESPONDING = auto()  # Generating and delivering response (LLM + TTS + Playback)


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
    Uses observer pattern for state transition notifications.
    """

    def __init__(self):
        self._current_state = AgentState.IDLE
        self._current_sequence_id: Optional[str] = None
        self._transitions = self._build_transition_table()
        self._observers = []  # Observer pattern for cleanup/interrupts

    def _build_transition_table(self) -> dict:
        """
        Build the state transition table.
        Maps (current_state, event_type) -> new_state

        Minimal design with only 5 transitions:
        - Normal flow: IDLE → LISTENING → RESPONDING → IDLE
        - Interrupt: RESPONDING → LISTENING (user speaks during response)
        - Error recovery: any → IDLE
        """
        transitions = {
            # Normal conversation flow
            (AgentState.IDLE, EventType.SPEECH_STARTED): AgentState.LISTENING,
            (AgentState.LISTENING, EventType.ASR_COMPLETE): AgentState.RESPONDING,
            (AgentState.RESPONDING, EventType.PLAYBACK_DONE): AgentState.IDLE,

            # Interrupt: user speaks while agent is responding
            (AgentState.RESPONDING, EventType.SPEECH_STARTED): AgentState.LISTENING,

            # Restart: user speaks again while already listening (generates new sequence ID)
            (AgentState.LISTENING, EventType.SPEECH_STARTED): AgentState.LISTENING,

            # Error handling - return to idle from any state
            (AgentState.LISTENING, EventType.ERROR): AgentState.IDLE,
            (AgentState.RESPONDING, EventType.ERROR): AgentState.IDLE,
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
            # Allow ERROR and SHUTDOWN events regardless of sequence ID
            if event.type in [EventType.ERROR, EventType.SHUTDOWN]:
                return True
            # Allow SPEECH_STARTED to interrupt (it will generate new sequence ID)
            if event.type == EventType.SPEECH_STARTED:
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
        Notifies observers of state changes.
        """
        if not self.can_transition(event):
            logger.warning(
                f"Failed transition: {self._current_state.name} + {event.type.name} "
                f"(current_seq: {self._current_sequence_id}, event_seq: {event.sequence_id})"
            )
            return False

        old_state = self._current_state
        old_sequence_id = self._current_sequence_id
        new_state = self._transitions[(self._current_state, event.type)]

        # Generate new sequence ID when entering LISTENING state
        # ALWAYS generate new ID, even if already in LISTENING (restart scenario)
        # State machine OWNS sequence IDs (not VAD loop)
        if new_state == AgentState.LISTENING:
            from src.core.events import generate_sequence_id
            self._current_sequence_id = generate_sequence_id()
            logger.info(f"Generated new sequence ID: {self._current_sequence_id} (previous: {old_sequence_id})")

        # Clear sequence ID when returning to IDLE
        if new_state == AgentState.IDLE:
            logger.info(f"Clearing sequence ID: {self._current_sequence_id}")
            self._current_sequence_id = None

        # Update state
        self._current_state = new_state

        logger.info(
            f"State transition: {old_state.name} -> {new_state.name} "
            f"(event: {event.type.name}, seq: {self._current_sequence_id})"
        )

        # Notify observers (for cleanup/interrupts)
        self._notify_observers(old_state, new_state, event)

        return True

    def reset(self) -> None:
        """Reset to initial state."""
        self._current_state = AgentState.IDLE
        self._current_sequence_id = None
        logger.info("State machine reset to IDLE")

    def add_observer(self, observer_func):
        """
        Add an observer to be notified of state transitions.
        Observer signature: func(old_state, new_state, event)
        """
        self._observers.append(observer_func)

    def remove_observer(self, observer_func):
        """Remove an observer."""
        if observer_func in self._observers:
            self._observers.remove(observer_func)

    def _notify_observers(self, old_state: AgentState, new_state: AgentState, event: Event):
        """Notify all observers of a state transition."""
        for observer in self._observers:
            try:
                observer(old_state, new_state, event)
            except Exception as e:
                logger.error(f"Error in state transition observer: {e}", exc_info=True)
