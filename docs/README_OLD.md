# Real-Time Interruptible Voice Agent

Production-grade, event-driven voice agent with immediate interrupt capability.

## Architecture

**Event-Driven State Machine**
- Deterministic state transitions based on events
- Single source of truth (StateManager)
- Event sourcing for reproducibility

**Components:**
- `events.py`: Event system and event bus
- `state_machine.py`: State machine with transition logic
- `audio.py`: Audio capture and playback with low-latency interrupt
- `vad.py`: Voice Activity Detection (energy-based and WebRTC)
- `api_clients.py`: Cloud API clients (ASR, LLM, TTS)
- `voice_agent.py`: Main orchestrator
- `main.py`: Entry point

## State Machine

**States:**
- `IDLE`: No activity
- `LISTENING`: Capturing user speech
- `PROCESSING_SPEECH`: ASR transcribing
- `THINKING`: LLM generating response
- `SPEAKING`: TTS audio playing
- `INTERRUPTED`: Transitional state during interruption

**Key Events:**
- `SPEECH_STARTED`: User starts speaking
- `SPEECH_ENDED`: User stops speaking
- `INTERRUPT`: User speaks during agent activity
- `ASR_COMPLETE`: Transcription ready
- `LLM_TOKEN`: LLM token generated
- `TTS_CHUNK`: Audio chunk ready
- `PLAYBACK_DONE`: Playback finished

## Concurrency Model

**Thread Safety:**
- Main thread: asyncio event loop
- Audio thread: sounddevice callbacks
- Communication: asyncio.Queue with call_soon_threadsafe()

**Cancellation:**
- All pipeline tasks cancellable via asyncio.Task.cancel()
- Sequence IDs prevent race conditions
- Interrupt clears all queues and stops playback immediately

## Installation

```bash
# Install dependencies
pip install -r requirements.txt

# Optional: WebRTC VAD (better quality)
pip install webrtcvad
```

## Configuration

Set environment variables:

```bash
# Required: Hugging Face API key
export HF_API_KEY="your_hf_api_key"

# Optional: Custom API endpoints
export ASR_API_URL="https://api-inference.huggingface.co/models/openai/whisper-base"
export LLM_API_URL="https://api-inference.huggingface.co/models/meta-llama/Llama-3.2-3B-Instruct/v1/chat/completions"
export TTS_API_URL="https://api-inference.huggingface.co/models/facebook/fastspeech2-en-ljspeech"

# Optional: Use WebRTC VAD
export USE_WEBRTC_VAD="true"
```

Or create a `.env` file:

```
HF_API_KEY=your_hf_api_key
USE_WEBRTC_VAD=false
```

## Usage

```bash
python main.py
```

The agent will:
1. Start listening for speech
2. Detect when you start speaking (VAD)
3. Transcribe your speech (ASR)
4. Generate response (LLM)
5. Speak response (TTS)
6. **Immediately interrupt** if you start speaking during response

## API Endpoints

**Default Configuration:**
- ASR: Hugging Face Whisper
- LLM: Llama 3.2 3B Instruct
- TTS: FastSpeech2

**Alternative APIs:**
You can use any OpenAI-compatible API by setting the appropriate environment variables.

## Race Condition Prevention

**Sequence IDs:**
- Each user utterance gets unique sequence_id
- Events carry sequence_id
- Stale events (mismatched sequence_id) are ignored

**State Authority:**
- Only StateManager modifies state
- All components read state, never write
- Events are processed sequentially via single queue

**Queue Management:**
- Audio playback queue cleared on interrupt
- LLM token buffer discarded on interrupt
- TTS request queue flushed on interrupt

## Determinism

- State machine transitions are deterministic given event sequence
- No implicit state changes
- Event log can be replayed to reproduce execution

## Low-Latency Interruption

**Key Mechanisms:**
1. VAD runs continuously, even during SPEAKING state
2. Audio playback uses 50ms chunks
3. `stop_immediate()` clears buffer and halts current chunk
4. Task cancellation propagates through pipeline
5. All queues cleared atomically

**Typical Interrupt Latency:** 50-150ms

## Production Considerations

**Error Handling:**
- All API calls wrapped in asyncio.wait_for() with timeout
- Exponential backoff on transient failures
- Circuit breaker pattern recommended for API health
- Graceful degradation if API unavailable

**Monitoring:**
- Structured logging with timestamps
- Event log for debugging race conditions
- State transition history

**Scalability:**
- Single-user agent (one conversation at a time)
- For multi-user, instantiate multiple VoiceAgent instances
- Consider WebRTC VAD for better quality

## Testing

**Unit Tests:**
```bash
# Test state machine
python -m pytest tests/test_state_machine.py

# Test event system
python -m pytest tests/test_events.py
```

**Integration Tests:**
```bash
# Test full pipeline with mock APIs
python -m pytest tests/test_integration.py
```

## Troubleshooting

**No audio input/output:**
- Check sounddevice installation
- Verify microphone/speaker permissions
- List available devices: `python -m sounddevice`

**API errors:**
- Verify HF_API_KEY is set
- Check API endpoint URLs
- Ensure model is available (may need to wait for cold start)

**VAD too sensitive/insensitive:**
- Adjust `energy_threshold` in vad.py
- Try WebRTC VAD for better quality
- Tune `speech_frames_threshold` and `silence_frames_threshold`

## License

MIT
