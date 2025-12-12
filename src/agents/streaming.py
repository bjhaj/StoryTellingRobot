"""
Streaming voice agent orchestrator with low-latency interrupt support.
Uses WebSocket/SSE streaming APIs for ASR, LLM, and TTS.
"""

import asyncio
import logging
from typing import Optional

from src.core.events import EventBus, Event, EventType
from src.core.state_machine import StateMachine, AgentState
from src.audio.audio_io import AudioCapture, AudioPlayback
from src.audio.vad import VoiceActivityDetector, WebRTCVAD
from src.clients import DeepgramASRClient, GroqLLMClient, CartesiaTTSClient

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

        # Register observer for state transitions (handles interrupts/cleanup)
        self.state_machine.add_observer(self._on_state_transition)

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

        # Playback completion tracking
        self.pending_playback_chunks = 0
        self.pending_playback_sequence_id: Optional[str] = None
        self.playback_total_duration = 0.0  # Track total duration of all chunks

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
        # Handle events that don't change state
        if event.type == EventType.ASR_PARTIAL:
            transcript = event.data.get("transcript", "")
            is_final = event.data.get("is_final", False)
            logger.info(f"ASR partial: {transcript} (final={is_final})")
            return

        if event.type == EventType.TTS_CHUNK:
            # TTS chunks don't change state, just play audio
            audio_chunk = event.data.get("audio_chunk")
            if audio_chunk is not None:
                await self.audio_playback.play_chunk(audio_chunk)
                # Track pending chunks and total duration
                chunk_duration = len(audio_chunk) / self.audio_playback.sample_rate
                self.pending_playback_chunks += 1
                self.playback_total_duration += chunk_duration
                self.pending_playback_sequence_id = event.sequence_id
                logger.debug(f"TTS chunk queued: duration={chunk_duration:.3f}s, total_duration={self.playback_total_duration:.3f}s, pending={self.pending_playback_chunks}")
            return

        if event.type == EventType.LLM_TOKEN:
            # LLM tokens don't change state, just for monitoring
            return

        if event.type == EventType.TTS_COMPLETE:
            # TTS complete - start timer to emit PLAYBACK_DONE when all chunks finish
            logger.debug(f"TTS generation complete, waiting {self.playback_total_duration:.3f}s for playback to finish")
            if self.playback_total_duration > 0 and event.sequence_id:
                asyncio.create_task(self._wait_for_playback_complete(event.sequence_id))
            return

        if event.type == EventType.SPEECH_ENDED:
            # Speech ended is informational - state changes on ASR_COMPLETE
            logger.debug("Speech ended, waiting for ASR final result")
            return

        # Try to transition state
        if not self.state_machine.transition(event):
            return

        new_state = self.state_machine.current_state

        # Execute state-specific actions
        # Note: sequence_id is now generated by state machine, not passed in event
        sequence_id = self.state_machine.current_sequence_id

        if new_state == AgentState.LISTENING:
            # Start streaming ASR
            await self._start_streaming_asr(sequence_id)

        elif new_state == AgentState.RESPONDING:
            # ASR complete, stop ASR stream and start LLM+TTS pipeline
            await self._stop_streaming_asr()
            transcript = event.data.get("transcript", "")
            await self._start_response_pipeline(transcript, sequence_id)

        elif new_state == AgentState.IDLE:
            # Clean up any remaining tasks
            await self._cleanup_tasks()

    async def _vad_loop(self):
        """
        VAD loop - monitors audio and emits speech events.
        Simplified: no sequence ID generation, no interrupt logic.
        State machine handles all sequence ID management.
        Includes echo cancellation to prevent detecting own voice.
        """
        logger.info("VAD loop started")

        frame_size = self.vad.frame_size
        is_speaking = False  # Track current VAD state
        last_playback_end_time = 0  # Track when playback ended for cooldown
        was_playing = False  # Track previous playback state to detect transitions

        while self.is_running:
            try:
                audio_chunk = self.audio_capture.get_audio_chunk(frame_size)

                if audio_chunk is None:
                    await asyncio.sleep(0.01)
                    continue

                # Feed to ASR stream if active
                # State machine will handle stopping when needed
                if self.current_audio_stream_queue and is_speaking:
                    try:
                        self.current_audio_stream_queue.put_nowait(audio_chunk)
                    except asyncio.QueueFull:
                        logger.warning("ASR audio queue full, dropping frame")

                # Process with VAD
                vad_result = self.vad.process_frame(audio_chunk)

                # Echo cancellation: suppress VAD while agent is playing audio
                import time
                current_time = time.time()
                cooldown_period = 0.5  # 500ms cooldown after playback ends

                # Detect playback state changes
                if self.audio_playback.is_playing:
                    # Currently playing
                    if is_speaking:
                        # Was detecting speech, but now we're playing - cancel it
                        is_speaking = False
                        logger.debug("Suppressing VAD during playback")
                    was_playing = True
                    continue  # Skip VAD processing entirely while playing
                elif was_playing:
                    # Playback just ended (transition from playing → not playing)
                    last_playback_end_time = current_time
                    was_playing = False
                    logger.debug(f"Playback ended, starting {cooldown_period}s cooldown")

                # Cooldown period after playback
                if current_time - last_playback_end_time < cooldown_period:
                    if is_speaking:
                        is_speaking = False
                        logger.debug("Suppressing VAD during cooldown period")
                    continue  # Skip VAD processing during cooldown

                if vad_result is True and not is_speaking:
                    # Speech started
                    is_speaking = True
                    await self.event_bus.publish(
                        Event(type=EventType.SPEECH_STARTED)
                    )

                elif vad_result is False and is_speaking:
                    # Speech ended
                    is_speaking = False
                    await self.event_bus.publish(
                        Event(type=EventType.SPEECH_ENDED)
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

        # Callback for partial results - must be sync function
        def on_partial(transcript: str, is_final: bool):
            # Create task to publish events asynchronously
            asyncio.create_task(self.event_bus.publish(
                Event(
                    type=EventType.ASR_PARTIAL,
                    sequence_id=sequence_id,
                    data={"transcript": transcript, "is_final": is_final},
                )
            ))

            # Emit ASR_COMPLETE on final result
            if is_final:
                asyncio.create_task(self.event_bus.publish(
                    Event(
                        type=EventType.ASR_COMPLETE,
                        sequence_id=sequence_id,
                        data={"transcript": transcript},
                    )
                ))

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
            # Clear reference immediately to prevent VAD from feeding more audio
            self.current_audio_stream_queue = None

    async def _start_response_pipeline(self, transcript: str, sequence_id: str):
        """Start the response pipeline: LLM → TTS → Playback."""
        try:
            logger.info(f"Responding to: {transcript}")

            # Start LLM+TTS pipeline
            task = asyncio.create_task(self._llm_tts_pipeline(transcript, sequence_id))
            self.current_tasks["llm"] = self.llm_client
            self.current_tasks["tts"] = self.tts_client
            chunk_count = await task

            # Check if TTS produced audio
            if chunk_count > 0:
                logger.info(f"TTS completed - {chunk_count} chunks queued for playback")
                # NOTE: Do NOT emit PLAYBACK_DONE here!
                # The playback loop will emit PLAYBACK_DONE when the buffer is actually empty
                # and all audio has finished playing through the speakers.
            else:
                logger.warning("TTS produced no audio chunks - returning to IDLE via ERROR")
                await self.event_bus.publish(
                    Event(type=EventType.ERROR, sequence_id=sequence_id,
                          data={"error": "No audio produced by TTS"})
                )

        except asyncio.CancelledError:
            logger.info("Response pipeline cancelled")
        except Exception as e:
            logger.error(f"Response error: {e}", exc_info=True)
            await self.event_bus.publish(
                Event(type=EventType.ERROR, sequence_id=sequence_id)
            )

    async def _llm_tts_pipeline(self, transcript: str, sequence_id: str) -> int:
        """
        Stream LLM tokens through TTS.
        Returns the number of TTS chunks produced.
        """
        chunk_count = 0
        try:
            # Stream LLM tokens
            llm_stream = self.llm_client.generate_stream(transcript)

            # Stream through TTS
            tts_stream = self.tts_client.synthesize_stream(llm_stream)

            # Process TTS chunks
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
                chunk_count += 1

            # Emit completion
            if not self.tts_client.is_cancelled():
                await self.event_bus.publish(
                    Event(type=EventType.TTS_COMPLETE, sequence_id=sequence_id)
                )

            logger.info(f"TTS pipeline produced {chunk_count} audio chunks")
            return chunk_count

        except asyncio.CancelledError:
            logger.info("LLM/TTS pipeline cancelled")
            raise

    def _on_state_transition(self, old_state: AgentState, new_state: AgentState, event: Event):
        """
        Observer callback for state transitions.
        Handles cleanup and interrupts using observer pattern.
        """
        # Detect interrupt: transitioning from RESPONDING to LISTENING
        if old_state == AgentState.RESPONDING and new_state == AgentState.LISTENING:
            logger.info("Interrupt detected - cancelling response pipeline")
            self._cancel_response_pipeline()
            # Stop any old ASR stream before new one starts in _handle_event
            asyncio.create_task(self._stop_streaming_asr())

        # Detect ASR completion: transitioning from LISTENING to RESPONDING
        elif old_state == AgentState.LISTENING and new_state == AgentState.RESPONDING:
            # Stop feeding audio to ASR (it's done)
            # ASR stream will be stopped in _handle_event
            pass

    def _cancel_response_pipeline(self):
        """Cancel all response generation tasks (LLM + TTS + Playback)."""
        # Cancel LLM
        if "llm" in self.current_tasks:
            self.current_tasks["llm"].cancel()

        # Cancel TTS
        if "tts" in self.current_tasks:
            self.current_tasks["tts"].cancel()

        # Stop playback immediately
        self.audio_playback.stop_immediate()

        # Clear audio buffer
        self.audio_capture.clear_buffer()

        # Reset VAD
        self.vad.reset()

        # Reset playback tracking (chunks were cancelled, not played)
        self.pending_playback_chunks = 0
        self.pending_playback_sequence_id = None
        self.playback_total_duration = 0.0

        logger.info("Response pipeline cancelled")

    async def _wait_for_playback_complete(self, sequence_id: str):
        """
        Wait for all queued audio chunks to finish playing, then emit PLAYBACK_DONE.
        Called once when TTS completes, not per chunk.
        """
        total_duration = self.playback_total_duration
        logger.info(f"Waiting {total_duration:.3f}s for {self.pending_playback_chunks} chunks to play")

        # Wait for all chunks to play
        await asyncio.sleep(total_duration)

        # Add small buffer for safety
        await asyncio.sleep(0.1)

        # Emit PLAYBACK_DONE
        logger.info(f"All playback completed ({total_duration:.3f}s) - emitting PLAYBACK_DONE")
        await self.event_bus.publish(
            Event(type=EventType.PLAYBACK_DONE, sequence_id=sequence_id)
        )

        # Reset tracking
        self.pending_playback_chunks = 0
        self.pending_playback_sequence_id = None
        self.playback_total_duration = 0.0

    async def _on_playback_complete(self):
        """Called when playback loop terminates (not used for normal playback completion)."""
        # This is only called when the playback loop itself exits (shutdown)
        logger.debug("Playback loop terminated")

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

        # Queue already cleared in _stop_streaming_asr()
