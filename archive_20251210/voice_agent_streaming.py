"""
Streaming voice agent orchestrator with low-latency interrupt support.
Uses WebSocket/SSE streaming APIs for ASR, LLM, and TTS.
"""

import asyncio
import logging
from typing import Optional
import numpy as np

from events import EventBus, Event, EventType, generate_sequence_id
from state_machine import StateMachine, AgentState
from audio import AudioCapture, AudioPlayback
from vad import VoiceActivityDetector, WebRTCVAD
from api_clients import DeepgramASRClient, GroqLLMClient, CartesiaTTSClient

logger = logging.getLogger(__name__)


class StreamingVoiceAgent:
    """
    Streaming voice agent with ultra-low latency.
    Uses WebSocket for ASR/TTS and SSE for LLM.
    """

    def __init__(
        self,
        deepgram_api_key: str,
        groq_api_key: str,
        cartesia_api_key: str,
        use_webrtc_vad: bool = True,  # Default to True for better quality
    ):
        # Event system
        self.event_bus = EventBus()
        self.state_machine = StateMachine()

        # Audio components
        self.audio_capture = AudioCapture()
        self.audio_playback = AudioPlayback(sample_rate=22050)

        # VAD - prefer WebRTC for production
        if use_webrtc_vad:
            try:
                self.vad = WebRTCVAD(sample_rate=16000, frame_duration_ms=20)
                logger.info("Using WebRTC VAD")
            except ImportError:
                logger.warning("WebRTC VAD not available, falling back to energy-based VAD")
                self.vad = VoiceActivityDetector(sample_rate=16000)
        else:
            self.vad = VoiceActivityDetector(sample_rate=16000)

        # Streaming API clients
        self.asr_client = DeepgramASRClient(api_key=deepgram_api_key)
        self.llm_client = GroqLLMClient(api_key=groq_api_key)
        self.tts_client = CartesiaTTSClient(api_key=cartesia_api_key)

        # Task tracking
        self.current_tasks = {}

        # Control
        self.is_running = False
        self.main_loop_task: Optional[asyncio.Task] = None
        self.vad_task: Optional[asyncio.Task] = None
        self.playback_task: Optional[asyncio.Task] = None

        # ASR streaming state
        self.current_audio_stream_queue: Optional[asyncio.Queue] = None

    async def start(self):
        """Start the streaming voice agent."""
        logger.info("Starting streaming voice agent...")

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

        logger.info("Streaming voice agent started - speak to begin")

    async def stop(self):
        """Stop the streaming voice agent."""
        logger.info("Stopping streaming voice agent...")

        self.is_running = False

        # Stop audio
        self.audio_capture.stop()
        self.audio_playback.stop()

        # Cancel all tasks
        tasks_to_cancel = [
            self.main_loop_task,
            self.vad_task,
            self.playback_task,
        ]

        for task in tasks_to_cancel:
            if task:
                task.cancel()

        await asyncio.gather(*tasks_to_cancel, return_exceptions=True)

        logger.info("Streaming voice agent stopped")

    async def _main_event_loop(self):
        """Main event processing loop."""
        logger.info("Main event loop started")

        while self.is_running:
            try:
                event = await self.event_bus.get_event()
                logger.debug(f"Event: {event.type.name} (seq: {event.sequence_id})")

                await self._handle_event(event)

            except asyncio.CancelledError:
                logger.info("Main event loop cancelled")
                break
            except Exception as e:
                logger.error(f"Error in main event loop: {e}", exc_info=True)
                await self.event_bus.publish(
                    Event(type=EventType.ERROR, data={"error": str(e)})
                )

        logger.info("Main event loop stopped")

    async def _handle_event(self, event: Event):
        """Handle an event based on current state."""
        current_state = self.state_machine.current_state

        # INTERRUPT has highest priority
        if event.type == EventType.INTERRUPT:
            await self._handle_interrupt(current_state)
            self.state_machine.transition(event)
            return

        # Handle ASR_PARTIAL (doesn't change state)
        if event.type == EventType.ASR_PARTIAL:
            transcript = event.data.get("transcript", "")
            is_final = event.data.get("is_final", False)
            logger.info(f"ASR partial: {transcript} (final={is_final})")
            # Could update UI here in a real app
            return

        # Try to transition state
        if not self.state_machine.transition(event):
            return

        new_state = self.state_machine.current_state

        # Execute state-specific actions
        if new_state == AgentState.LISTENING:
            # Start streaming ASR
            await self._start_streaming_asr(event.sequence_id)

        elif new_state == AgentState.PROCESSING_SPEECH:
            # Stop ASR stream
            await self._stop_streaming_asr()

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
            await self._cleanup_tasks()

    async def _vad_loop(self):
        """VAD loop - monitors audio and emits speech events."""
        logger.info("VAD loop started")

        frame_size = self.vad.frame_size
        current_sequence_id = None

        while self.is_running:
            try:
                audio_chunk = self.audio_capture.get_audio_chunk(frame_size)

                if audio_chunk is None:
                    await asyncio.sleep(0.01)
                    continue

                # Also feed to ASR stream if active
                if self.current_audio_stream_queue:
                    try:
                        self.current_audio_stream_queue.put_nowait(audio_chunk)
                    except asyncio.QueueFull:
                        logger.warning("ASR audio queue full, dropping frame")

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

                await asyncio.sleep(0.005)  # 5ms loop

            except asyncio.CancelledError:
                logger.info("VAD loop cancelled")
                break
            except Exception as e:
                logger.error(f"Error in VAD loop: {e}", exc_info=True)

        logger.info("VAD loop stopped")

    async def _start_streaming_asr(self, sequence_id: str):
        """Start streaming ASR with Deepgram."""
        logger.info("Starting streaming ASR")

        # Create audio stream queue
        self.current_audio_stream_queue = asyncio.Queue(maxsize=100)

        # Create async generator from queue
        async def audio_stream():
            while True:
                try:
                    chunk = await asyncio.wait_for(
                        self.current_audio_stream_queue.get(),
                        timeout=5.0
                    )
                    if chunk is None:  # Sentinel
                        break
                    yield chunk
                except asyncio.TimeoutError:
                    break

        # Callback for partial results
        async def on_partial(transcript: str, is_final: bool):
            await self.event_bus.publish(
                Event(
                    type=EventType.ASR_PARTIAL,
                    sequence_id=sequence_id,
                    data={"transcript": transcript, "is_final": is_final},
                )
            )

            # Emit ASR_COMPLETE on final result
            if is_final:
                await self.event_bus.publish(
                    Event(
                        type=EventType.ASR_COMPLETE,
                        sequence_id=sequence_id,
                        data={"transcript": transcript},
                    )
                )

        # Start ASR task
        task = asyncio.create_task(
            self.asr_client.transcribe_stream(audio_stream(), on_partial=on_partial)
        )
        self.asr_client.set_task(task)
        self.current_tasks["asr"] = self.asr_client

    async def _stop_streaming_asr(self):
        """Stop streaming ASR."""
        if self.current_audio_stream_queue:
            # Send sentinel to stop stream
            await self.current_audio_stream_queue.put(None)
            self.current_audio_stream_queue = None

    async def _process_thinking(self, transcript: str, sequence_id: str):
        """Process transcript with LLM and TTS pipeline."""
        try:
            logger.info(f"Processing: {transcript}")

            # Start LLM+TTS pipeline
            task = asyncio.create_task(self._llm_tts_pipeline(transcript, sequence_id))
            self.current_tasks["llm"] = self.llm_client
            self.current_tasks["tts"] = self.tts_client
            await task

        except asyncio.CancelledError:
            logger.info("Thinking cancelled")
        except Exception as e:
            logger.error(f"Thinking error: {e}", exc_info=True)
            await self.event_bus.publish(
                Event(type=EventType.ERROR, sequence_id=sequence_id)
            )

    async def _llm_tts_pipeline(self, transcript: str, sequence_id: str):
        """Stream LLM tokens through TTS."""
        try:
            # Stream LLM tokens
            llm_stream = self.llm_client.generate_stream(transcript)

            # Stream through TTS
            tts_stream = self.tts_client.synthesize_stream(llm_stream)

            # Process TTS chunks
            first_chunk = True
            async for audio_chunk in tts_stream:
                if self.llm_client.is_cancelled() or self.tts_client.is_cancelled():
                    break

                # Emit TTS chunk
                await self.event_bus.publish(
                    Event(
                        type=EventType.TTS_CHUNK,
                        sequence_id=sequence_id,
                        data={"audio_chunk": audio_chunk},
                    )
                )
                first_chunk = False

            # Emit completion
            if not self.tts_client.is_cancelled():
                await self.event_bus.publish(
                    Event(type=EventType.TTS_COMPLETE, sequence_id=sequence_id)
                )

        except asyncio.CancelledError:
            logger.info("LLM/TTS pipeline cancelled")
            raise

    async def _handle_interrupt(self, old_state: AgentState):
        """Handle interrupt - cancel all ongoing tasks."""
        logger.info(f"Interrupt from state: {old_state.name}")

        # Determine what to cancel
        cancellations = self.state_machine.requires_cancellation(old_state)

        if "asr" in cancellations and "asr" in self.current_tasks:
            self.current_tasks["asr"].cancel()
            await self._stop_streaming_asr()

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
        """Called when playback completes."""
        sequence_id = self.state_machine.current_sequence_id
        await self.event_bus.publish(
            Event(type=EventType.PLAYBACK_DONE, sequence_id=sequence_id or "")
        )

    async def _cleanup_tasks(self):
        """Clean up completed tasks."""
        # Reset client states
        if "asr" in self.current_tasks:
            self.current_tasks["asr"].reset()
        if "llm" in self.current_tasks:
            self.current_tasks["llm"].reset()
        if "tts" in self.current_tasks:
            self.current_tasks["tts"].reset()

        self.current_tasks.clear()
