"""
Main voice agent orchestrator.
Wires together all components and manages the event-driven pipeline.
"""

import asyncio
import logging
from typing import Optional
import numpy as np

from events import EventBus, Event, EventType, generate_sequence_id
from state_machine import StateMachine, AgentState
from audio import AudioCapture, AudioPlayback
from vad import VoiceActivityDetector, WebRTCVAD
from api_clients import ASRClient, LLMClient, TTSClient

logger = logging.getLogger(__name__)


class VoiceAgent:
    """
    Main orchestrator for the real-time interruptible voice agent.
    Event-driven architecture with state machine control.
    """

    def __init__(
        self,
        asr_config: dict,
        llm_config: dict,
        tts_config: dict,
        use_webrtc_vad: bool = False,
    ):
        # Event system
        self.event_bus = EventBus()
        self.state_machine = StateMachine()

        # Audio components
        self.audio_capture = AudioCapture(event_callback=self._audio_event_callback)
        self.audio_playback = AudioPlayback(
            sample_rate=tts_config.get("sample_rate", 22050)
        )

        # VAD
        if use_webrtc_vad:
            self.vad = WebRTCVAD(sample_rate=16000)
        else:
            self.vad = VoiceActivityDetector(sample_rate=16000)

        # API clients
        self.asr_client = ASRClient(**asr_config)
        self.llm_client = LLMClient(**llm_config)
        self.tts_client = TTSClient(**tts_config)

        # Task tracking for cancellation
        self.current_tasks = {}

        # Control
        self.is_running = False
        self.main_loop_task: Optional[asyncio.Task] = None
        self.vad_task: Optional[asyncio.Task] = None
        self.playback_task: Optional[asyncio.Task] = None

    async def start(self):
        """Start the voice agent."""
        logger.info("Starting voice agent...")

        self.is_running = True

        # Start audio
        self.audio_capture.start()
        self.audio_playback.start()

        # Start tasks
        self.main_loop_task = asyncio.create_task(self._main_event_loop())
        self.vad_task = asyncio.create_task(self._vad_loop())
        self.playback_task = asyncio.create_task(
            self.audio_playback.playback_loop(self._on_playback_complete)
        )

        logger.info("Voice agent started")

    async def stop(self):
        """Stop the voice agent."""
        logger.info("Stopping voice agent...")

        self.is_running = False

        # Stop audio
        self.audio_capture.stop()
        self.audio_playback.stop()

        # Cancel all tasks
        if self.main_loop_task:
            self.main_loop_task.cancel()
        if self.vad_task:
            self.vad_task.cancel()
        if self.playback_task:
            self.playback_task.cancel()

        # Wait for tasks to complete
        await asyncio.gather(
            self.main_loop_task,
            self.vad_task,
            self.playback_task,
            return_exceptions=True,
        )

        logger.info("Voice agent stopped")

    async def _main_event_loop(self):
        """Main event processing loop."""
        logger.info("Main event loop started")

        while self.is_running:
            try:
                # Get next event
                event = await self.event_bus.get_event()

                logger.debug(f"Processing event: {event.type.name} (seq: {event.sequence_id})")

                # Handle event based on current state
                await self._handle_event(event)

            except asyncio.CancelledError:
                logger.info("Main event loop cancelled")
                break
            except Exception as e:
                logger.error(f"Error in main event loop: {e}", exc_info=True)
                # Emit error event
                await self.event_bus.publish(
                    Event(type=EventType.ERROR, data={"error": str(e)})
                )

        logger.info("Main event loop stopped")

    async def _handle_event(self, event: Event):
        """
        Handle an event based on current state.
        This is the core state machine logic.
        """
        current_state = self.state_machine.current_state

        # Handle INTERRUPT event specially - highest priority
        if event.type == EventType.INTERRUPT:
            await self._handle_interrupt(current_state)
            self.state_machine.transition(event)
            return

        # Try to transition state
        if not self.state_machine.transition(event):
            # No valid transition, ignore event
            return

        # Get new state after transition
        new_state = self.state_machine.current_state

        # Execute state-specific actions
        if new_state == AgentState.LISTENING:
            # Start listening - already capturing
            pass

        elif new_state == AgentState.PROCESSING_SPEECH:
            # Speech ended, get audio and send to ASR
            await self._process_speech(event.sequence_id)

        elif new_state == AgentState.THINKING:
            # ASR complete, send to LLM
            transcript = event.data.get("transcript", "")
            await self._process_thinking(transcript, event.sequence_id)

        elif new_state == AgentState.SPEAKING:
            # TTS chunk ready, play it
            audio_chunk = event.data.get("audio_chunk")
            if audio_chunk is not None:
                await self.audio_playback.play_chunk(audio_chunk)

        elif new_state == AgentState.IDLE:
            # Return to idle, cleanup
            await self._cleanup_tasks()

    async def _vad_loop(self):
        """
        Voice Activity Detection loop.
        Runs continuously and emits SPEECH_STARTED/ENDED/INTERRUPT events.
        """
        logger.info("VAD loop started")

        frame_size = self.vad.frame_size
        current_sequence_id = None

        while self.is_running:
            try:
                # Get audio chunk
                audio_chunk = self.audio_capture.get_audio_chunk(frame_size)

                if audio_chunk is None:
                    await asyncio.sleep(0.01)  # Wait for more audio
                    continue

                # Process with VAD
                vad_result = self.vad.process_frame(audio_chunk)

                if vad_result is True:
                    # Speech started
                    current_sequence_id = generate_sequence_id()

                    # Check if we need to interrupt
                    if self.state_machine.is_interruptible():
                        await self.event_bus.publish(
                            Event(
                                type=EventType.INTERRUPT,
                                sequence_id=current_sequence_id,
                            )
                        )

                    # Emit speech started
                    await self.event_bus.publish(
                        Event(
                            type=EventType.SPEECH_STARTED,
                            sequence_id=current_sequence_id,
                        )
                    )

                elif vad_result is False:
                    # Speech ended
                    if current_sequence_id:
                        await self.event_bus.publish(
                            Event(
                                type=EventType.SPEECH_ENDED,
                                sequence_id=current_sequence_id,
                            )
                        )

                await asyncio.sleep(0.01)  # Small delay to prevent tight loop

            except asyncio.CancelledError:
                logger.info("VAD loop cancelled")
                break
            except Exception as e:
                logger.error(f"Error in VAD loop: {e}", exc_info=True)

        logger.info("VAD loop stopped")

    async def _process_speech(self, sequence_id: str):
        """Process captured speech with ASR."""
        try:
            # Get all captured audio
            audio_data = self.audio_capture.get_all_audio()

            if len(audio_data) == 0:
                logger.warning("No audio data captured")
                await self.event_bus.publish(
                    Event(type=EventType.ERROR, sequence_id=sequence_id)
                )
                return

            logger.info(f"Processing {len(audio_data)} audio samples")

            # Create ASR task
            task = asyncio.create_task(
                self.asr_client.transcribe(audio_data, sample_rate=16000)
            )
            self.asr_client.set_task(task)
            self.current_tasks["asr"] = self.asr_client

            # Wait for transcription
            transcript = await task

            # Emit ASR complete event
            await self.event_bus.publish(
                Event(
                    type=EventType.ASR_COMPLETE,
                    sequence_id=sequence_id,
                    data={"transcript": transcript},
                )
            )

        except asyncio.CancelledError:
            logger.info("ASR processing cancelled")
        except Exception as e:
            logger.error(f"ASR processing error: {e}", exc_info=True)
            await self.event_bus.publish(
                Event(type=EventType.ERROR, sequence_id=sequence_id)
            )

    async def _process_thinking(self, transcript: str, sequence_id: str):
        """Process transcript with LLM and TTS."""
        try:
            logger.info(f"Processing transcript: {transcript}")

            # Create LLM task
            task = asyncio.create_task(self._llm_and_tts_pipeline(transcript, sequence_id))
            self.current_tasks["llm"] = self.llm_client
            await task

        except asyncio.CancelledError:
            logger.info("Thinking processing cancelled")
        except Exception as e:
            logger.error(f"Thinking processing error: {e}", exc_info=True)
            await self.event_bus.publish(
                Event(type=EventType.ERROR, sequence_id=sequence_id)
            )

    async def _llm_and_tts_pipeline(self, transcript: str, sequence_id: str):
        """
        Run LLM and TTS in pipeline.
        LLM streams tokens -> TTS synthesizes sentences -> Audio plays.
        """
        try:
            # Stream LLM tokens
            llm_stream = self.llm_client.generate_stream(transcript)

            # Stream TTS from LLM tokens
            tts_stream = self.tts_client.synthesize_stream(llm_stream)

            # Process TTS chunks
            first_chunk = True
            async for audio_chunk in tts_stream:
                if self.llm_client.is_cancelled() or self.tts_client.is_cancelled():
                    break

                # Emit TTS chunk event
                event_type = EventType.TTS_CHUNK if first_chunk else EventType.TTS_CHUNK
                await self.event_bus.publish(
                    Event(
                        type=event_type,
                        sequence_id=sequence_id,
                        data={"audio_chunk": audio_chunk},
                    )
                )
                first_chunk = False

            # Emit completion
            await self.event_bus.publish(
                Event(type=EventType.TTS_COMPLETE, sequence_id=sequence_id)
            )

        except asyncio.CancelledError:
            logger.info("LLM/TTS pipeline cancelled")
            raise

    async def _handle_interrupt(self, old_state: AgentState):
        """
        Handle interrupt event.
        Cancel ongoing tasks and clear queues.
        """
        logger.info(f"Handling interrupt from state: {old_state.name}")

        # Determine what needs cancellation
        cancellations = self.state_machine.requires_cancellation(old_state)

        # Cancel tasks
        if "asr" in cancellations and "asr" in self.current_tasks:
            self.current_tasks["asr"].cancel()

        if "llm" in cancellations and "llm" in self.current_tasks:
            self.current_tasks["llm"].cancel()

        if "tts" in cancellations and "tts" in self.current_tasks:
            self.current_tasks["tts"].cancel()

        if "playback" in cancellations:
            self.audio_playback.stop_immediate()

        # Clear audio buffer
        self.audio_capture.clear_buffer()

        # Reset VAD
        self.vad.reset()

        logger.info("Interrupt handled")

    async def _on_playback_complete(self):
        """Called when audio playback completes."""
        # Emit playback done event
        sequence_id = self.state_machine.current_sequence_id
        await self.event_bus.publish(
            Event(type=EventType.PLAYBACK_DONE, sequence_id=sequence_id or "")
        )

    async def _cleanup_tasks(self):
        """Clean up completed tasks."""
        self.current_tasks.clear()

    def _audio_event_callback(self, event_type: str, data: dict):
        """Callback for audio events from non-async context."""
        # Not currently used, but available for audio component events
        pass
