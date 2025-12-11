# System Architecture - Real-Time Interruptible Voice Agent

## Design Principles

1. **Event-Driven**: All state changes triggered by events
2. **Single Source of Truth**: StateManager is sole authority on state
3. **Deterministic**: State transitions reproducible from event log
4. **Low-Latency Interruption**: User speech immediately stops agent
5. **Cloud-First**: All models hosted on cloud endpoints

## Component Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                     Main Event Loop                          │
│                    (asyncio.run())                           │
├─────────────────────────────────────────────────────────────┤
│                                                              │
│  ┌──────────────┐      ┌──────────────┐                    │
│  │ VAD Loop     │─────▶│  Event Bus   │◀────┐              │
│  │ (async task) │      │ (Queue FIFO) │     │              │
│  └──────────────┘      └──────┬───────┘     │              │
│         ▲                     │              │              │
│         │                     ▼              │              │
│  ┌──────────────┐      ┌──────────────┐     │              │
│  │AudioCapture  │      │StateManager  │     │              │
│  │ (thread)     │      │ (event loop) │     │              │
│  └──────────────┘      └──────┬───────┘     │              │
│                               │              │              │
│                               ▼              │              │
│         ┌─────────────────────────────────┐  │              │
│         │   Pipeline Components           │  │              │
│         │  ┌────────┐  ┌────────┐        │  │              │
│         │  │  ASR   │─▶│  LLM   │─┐      │  │              │
│         │  │ Client │  │ Client │ │      │  │              │
│         │  └────────┘  └────────┘ │      │  │              │
│         │                         ▼      │  │              │
│         │              ┌────────┐ ┌──────▼──▼───┐          │
│         │              │  TTS   │ │AudioPlayback│          │
│         │              │ Client │ │  (thread)   │          │
│         │              └────────┘ └─────────────┘          │
│         └─────────────────────────────────────────┘        │
│                                                             │
└─────────────────────────────────────────────────────────────┘
```

## State Machine

### States

```
IDLE ──SPEECH_STARTED──▶ LISTENING ──SPEECH_ENDED──▶ PROCESSING_SPEECH
                                                             │
                                                             │
                                                             ▼
PLAYBACK_DONE ◀── SPEAKING ◀──TTS_CHUNK── THINKING ◀──ASR_COMPLETE
      │
      │
      ▼
    IDLE

       ANY_STATE ──INTERRUPT──▶ INTERRUPTED ──SPEECH_STARTED──▶ LISTENING
```

### Transition Table

| Current State      | Event           | Next State        | Actions                          |
|-------------------|-----------------|-------------------|----------------------------------|
| IDLE              | SPEECH_STARTED  | LISTENING         | None                             |
| LISTENING         | SPEECH_ENDED    | PROCESSING_SPEECH | Get audio buffer                 |
| PROCESSING_SPEECH | ASR_COMPLETE    | THINKING          | Start LLM                        |
| THINKING          | TTS_CHUNK       | SPEAKING          | Queue audio chunk                |
| SPEAKING          | PLAYBACK_DONE   | IDLE              | Cleanup                          |
| ANY               | INTERRUPT       | INTERRUPTED       | Cancel tasks, clear queues       |
| INTERRUPTED       | SPEECH_STARTED  | LISTENING         | Reset VAD                        |

## Event Flow

### Normal Conversation Flow

```
1. User speaks
   ↓
2. VAD detects speech → SPEECH_STARTED event
   ↓
3. State: IDLE → LISTENING
   ↓
4. User stops speaking
   ↓
5. VAD detects silence → SPEECH_ENDED event
   ↓
6. State: LISTENING → PROCESSING_SPEECH
   ↓
7. ASR transcribes audio → ASR_COMPLETE event
   ↓
8. State: PROCESSING_SPEECH → THINKING
   ↓
9. LLM generates tokens → TTS synthesizes → TTS_CHUNK events
   ↓
10. State: THINKING → SPEAKING
    ↓
11. Audio plays to completion → PLAYBACK_DONE event
    ↓
12. State: SPEAKING → IDLE
```

### Interrupt Flow

```
1. Agent is in SPEAKING state (or THINKING/PROCESSING_SPEECH)
   ↓
2. User starts speaking
   ↓
3. VAD detects speech → INTERRUPT event
   ↓
4. StateManager determines cancellations needed:
   - SPEAKING: Cancel TTS, stop playback
   - THINKING: Cancel LLM, cancel TTS
   - PROCESSING_SPEECH: Cancel ASR
   ↓
5. State: ANY → INTERRUPTED
   ↓
6. Tasks cancelled, queues cleared, audio stopped
   ↓
7. SPEECH_STARTED event emitted
   ↓
8. State: INTERRUPTED → LISTENING
   ↓
9. Normal flow continues
```

## Concurrency Model

### Threading Strategy

1. **Main Thread**: asyncio event loop
   - Runs StateManager
   - Processes events sequentially
   - Executes async tasks (ASR, LLM, TTS)

2. **Audio Callback Thread**: sounddevice thread
   - Captures microphone input
   - Plays speaker output
   - Posts events via `call_soon_threadsafe()`

### Async Tasks

- **VAD Loop**: Continuous task monitoring audio
- **Main Event Loop**: Sequential event processing
- **Playback Loop**: Audio chunk playback
- **Pipeline Tasks**: ASR, LLM, TTS (created on demand)

### Task Cancellation

```python
# Each task stores reference to asyncio.Task
task = asyncio.create_task(coroutine())
client.set_task(task)

# On interrupt
client.cancel()  # Sets flag and calls task.cancel()

# Pipeline coroutine checks flag
if client.is_cancelled():
    raise asyncio.CancelledError()
```

## Race Condition Prevention

### 1. Sequence IDs

Every user utterance gets a unique `sequence_id`:

```python
sequence_id = generate_sequence_id()  # UUID

event = Event(
    type=EventType.SPEECH_STARTED,
    sequence_id=sequence_id
)
```

Events with mismatched sequence_id are ignored:

```python
if event.sequence_id != self._current_sequence_id:
    logger.warning(f"Ignoring stale event {event.type}")
    return False
```

### 2. Single Event Queue

All events processed sequentially via single `asyncio.Queue`:

```python
# Producer (any thread)
await event_bus.publish(event)

# Consumer (StateManager only)
event = await event_bus.get_event()
```

### 3. State Authority

Only StateManager modifies state:

```python
class StateMachine:
    def transition(self, event: Event) -> bool:
        # Atomic state change
        old_state = self._current_state
        new_state = self._transitions[(old_state, event.type)]
        self._current_state = new_state
```

Components read state, never write:

```python
if state_machine.is_interruptible():
    # Safe read-only check
    await emit_interrupt()
```

### 4. Queue Management

On interrupt, all queues cleared atomically:

```python
def stop_immediate(self):
    self.stop_flag.set()  # Signal stop

    with self.stream_lock:
        self.current_audio = None  # Clear playing audio

    while not self.playback_queue.empty():
        self.playback_queue.get_nowait()  # Drain queue
```

## API Client Design

### Cancellable Operations

All API clients inherit from `CancellableTask`:

```python
class CancellableTask:
    def __init__(self):
        self._task = None
        self._cancelled = False

    def cancel(self):
        self._cancelled = True
        if self._task:
            self._task.cancel()
```

### Timeout and Retry

All API calls wrapped in timeout:

```python
async with session.post(url, timeout=aiohttp.ClientTimeout(total=30)) as response:
    # Process response
```

### Streaming

LLM and TTS support streaming to reduce latency:

```python
# LLM streams tokens
async for token in llm_client.generate_stream(text):
    if client.is_cancelled():
        break
    yield token

# TTS synthesizes sentences incrementally
async for audio_chunk in tts_client.synthesize_stream(token_stream):
    await playback_queue.put(audio_chunk)
```

## Audio Pipeline

### Capture

```python
AudioCapture (sounddevice callback thread)
  ↓
Circular Buffer (thread-safe deque)
  ↓
VAD Loop (30ms frames)
  ↓
Event Bus (SPEECH_STARTED/ENDED)
```

### Playback

```python
TTS generates audio chunks
  ↓
Event Bus (TTS_CHUNK events)
  ↓
StateManager transitions to SPEAKING
  ↓
Playback Queue (asyncio.Queue)
  ↓
AudioPlayback (sounddevice callback thread)
  ↓
Speaker
```

### Low-Latency Interrupt

- Playback uses 50ms chunks
- `stop_immediate()` halts current chunk
- Queue cleared before new playback
- Typical latency: 50-150ms

## Determinism Guarantees

### Event Sourcing

All state changes come from events:

```python
# Log all events
logger.info(f"{event.timestamp}: {event.type} (seq: {event.sequence_id})")

# Replay event log to reproduce execution
for event in event_log:
    state_machine.transition(event)
```

### No Implicit State Changes

State only changes via explicit events:

```python
# BAD: Implicit state change
if time.time() - last_activity > timeout:
    state = IDLE

# GOOD: Explicit timeout event
await event_bus.publish(Event(type=EventType.TIMEOUT))
```

### Idempotent Operations

Multiple identical events are safe:

```python
# Multiple INTERRUPT events OK
for _ in range(3):
    await event_bus.publish(Event(type=EventType.INTERRUPT))

# Result: Same as single interrupt
```

## Error Handling

### API Failures

```python
try:
    result = await api_client.call()
except asyncio.TimeoutError:
    logger.error("API timeout")
    await event_bus.publish(Event(type=EventType.ERROR))
except Exception as e:
    logger.error(f"API error: {e}")
    await event_bus.publish(Event(type=EventType.ERROR))
```

### State Transitions

```python
# ERROR event transitions to IDLE from any state
(AgentState.SPEAKING, EventType.ERROR): AgentState.IDLE
(AgentState.THINKING, EventType.ERROR): AgentState.IDLE
```

## Performance Characteristics

### Latency Breakdown

1. **VAD Detection**: 30-90ms (1-3 frames)
2. **ASR Transcription**: 500-2000ms (cloud API)
3. **LLM First Token**: 200-1000ms (cloud API)
4. **TTS Synthesis**: 100-500ms per sentence
5. **Audio Playback**: 50ms chunks

**Total User-to-Agent**: ~1-4 seconds

### Interrupt Latency

1. **VAD Detection**: 30ms
2. **Event Processing**: <1ms
3. **Task Cancellation**: <10ms
4. **Audio Stop**: 50ms (current chunk)

**Total Interrupt**: 50-150ms

### Memory Usage

- Circular audio buffer: ~30s @ 16kHz = 1.9MB
- Playback queue: ~10 chunks = 0.5MB
- Event queue: <1KB
- Total: <5MB typical

## Security Considerations

### API Keys

```python
# Never log API keys
logger.debug(f"API URL: {url}")  # OK
logger.debug(f"API key: {key}")  # NEVER

# Use environment variables
api_key = os.getenv("HF_API_KEY")
```

### Input Validation

```python
# Validate audio data
if audio_data.dtype != np.float32:
    raise ValueError("Invalid audio format")

# Limit transcript length
if len(transcript) > MAX_TRANSCRIPT_LENGTH:
    transcript = transcript[:MAX_TRANSCRIPT_LENGTH]
```

### Resource Limits

```python
# Limit conversation history
if len(self.conversation_history) > MAX_HISTORY:
    self.conversation_history = self.conversation_history[-MAX_HISTORY:]

# Timeout all API calls
async with timeout(30):
    await api_call()
```

## Testing Strategy

### Unit Tests

- State machine transitions
- Event validation
- VAD detection logic
- Audio buffer operations

### Integration Tests

- Full pipeline with mock APIs
- Interrupt scenarios
- Race condition tests
- Error recovery

### Load Tests

- Continuous operation
- Rapid interrupts
- API failure handling
- Memory leak detection
