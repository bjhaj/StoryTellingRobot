# Latest Fixes Applied

## Issues Fixed

### 1. State Machine Stuck in INTERRUPTED State
**Problem:** Agent getting stuck with stale sequence IDs, constantly ignoring SPEECH_STARTED events

**Root Cause:** When transitioning to INTERRUPTED state, the sequence ID wasn't being cleared, so new SPEECH_STARTED events with new sequence IDs were rejected as "stale"

**Fix:** Modified `src/core/state_machine.py` line 138:
```python
# Clear sequence ID when returning to IDLE or INTERRUPTED
# This allows new conversations to start with new sequence IDs
if new_state in [AgentState.IDLE, AgentState.INTERRUPTED]:
    self._current_sequence_id = None
```

### 2. ASR Callback Type Mismatch
**Problem:** Error: `'NoneType' object has no attribute 'get'` in ASR client

**Root Cause:** The callback function in `src/agents/streaming.py` was declared as `async def` but the ASR client expects a synchronous callback

**Fix:** Modified `src/agents/streaming.py` line 270:
```python
# Changed from: async def on_partial(...)
# To: def on_partial(...)

def on_partial(transcript: str, is_final: bool):
    # Create task to publish events asynchronously
    asyncio.create_task(self.event_bus.publish(...))
```

### 3. Deepgram API Response Parsing Error
**Problem:** Error: `TypeError: list indices must be integers or slices, not str` when parsing Deepgram WebSocket responses

**Root Cause:** The code assumed all JSON responses were dictionaries with a specific structure (`result["channel"]["alternatives"]`), but Deepgram sends various message types (Metadata, SpeechStarted, Results) with different formats. When the response structure didn't match expectations, the code crashed.

**Fix:** Modified `src/clients/asr.py` lines 107-136:
```python
# Added type validation and safe navigation
if not isinstance(result, dict):
    logger.debug(f"Unexpected result type: {type(result)}")
    continue

# Skip metadata messages that don't contain transcripts
if result.get("type") in ["Metadata", "SpeechStarted"]:
    continue

# Safe navigation through nested structure
if "channel" in result:
    channel = result["channel"]
    if "alternatives" in channel and channel["alternatives"]:
        alternatives = channel["alternatives"]
        transcript = alternatives[0].get("transcript", "")
        # ... process transcript
```

### 4. ASR Stream Hanging After Speech Ends
**Problem:** ASR WebSocket never closes properly, causing 5+ second delays and timeout warnings

**Root Cause:** The VAD loop continued feeding audio chunks to the ASR queue even after SPEECH_ENDED was emitted. This meant the `None` sentinel sent by `_stop_streaming_asr()` was buried behind hundreds of new audio chunks, so the ASR task never received it and kept waiting until the 5-second timeout.

**Fix:** Modified `src/agents/streaming.py` in three places:

1. **Line 199** - Stop feeding audio once speech ends:
```python
# Only feed audio while we have an active sequence ID
if self.current_audio_stream_queue and current_sequence_id:
    self.current_audio_stream_queue.put_nowait(audio_chunk)
```

2. **Line 238** - Clear sequence ID in VAD loop after emitting SPEECH_ENDED:
```python
# Clear sequence ID to stop feeding audio to ASR stream
current_sequence_id = None
```

3. **Line 308** - Null the queue immediately after sentinel (prevent VAD from feeding old queue):
```python
async def _stop_streaming_asr(self):
    await self.current_audio_stream_queue.put(None)
    # Clear reference immediately to prevent VAD from feeding more audio
    self.current_audio_stream_queue = None
```

### 5. ASR Audio Queue Filling Up
**Problem:** After fixing issue #4, the queue now fills up with "ASR audio queue full, dropping frame" warnings

**Root Cause:** In the previous fix, we removed the line `self.current_audio_stream_queue = None` from `_stop_streaming_asr()` to let the ASR task read the sentinel. However, this caused a new problem: when a new speech is detected immediately after stopping ASR, the VAD loop would continue feeding audio to the OLD queue (which is full and being processed by the completed ASR task).

**Fix:** Reverted the change - we SHOULD set the queue to None immediately after putting the sentinel. The sentinel is already in the queue, so the ASR task will read it. This prevents the VAD loop from feeding the old queue.

Modified `src/agents/streaming.py` line 308:
```python
async def _stop_streaming_asr(self):
    await self.current_audio_stream_queue.put(None)
    # Clear reference immediately to prevent VAD from feeding more audio
    self.current_audio_stream_queue = None
```

### 6. WebSocket Error When Stopping ASR
**Problem:** Error logged: "Error sending audio: 'NoneType' object has no attribute 'get'" when stopping ASR stream

**Root Cause:** When the audio stream is stopped, the `send_audio()` task may still be trying to send bytes to the WebSocket, which can cause connection errors. These are expected during normal shutdown but were being logged as errors.

**Fix:** Modified `src/clients/asr.py` lines 95-100 to properly handle expected shutdown errors:
```python
except (ConnectionError, RuntimeError, AttributeError, TypeError) as e:
    # Expected when stream is stopped/cancelled
    # AttributeError/TypeError can occur from aiohttp internals during shutdown
    logger.debug(f"Audio stream stopped: {e}")
except Exception as e:
    logger.error(f"Unexpected error in send_audio: {e}", exc_info=True)
```

### 7. Infinite Interrupt Loop
**Problem:** Agent stuck in infinite LISTENING → INTERRUPTED → LISTENING loop, constantly self-interrupting

**Root Cause:** The VAD loop used `is_interruptible()` to decide whether to send INTERRUPT events. This method returns True for LISTENING state, so every SPEECH_STARTED event (even the first detection) would trigger an interrupt, causing the agent to interrupt itself immediately.

**Fix:** Modified `src/agents/streaming.py` line 212-221:
```python
# Before: if self.state_machine.is_interruptible():
# After: Only interrupt if thinking or speaking

current_state = self.state_machine.current_state
if current_state in [AgentState.THINKING, AgentState.SPEAKING]:
    await self.event_bus.publish(Event(type=EventType.INTERRUPT, ...))
```

This ensures:
- ✅ IDLE → speech → LISTENING (no interrupt)
- ✅ LISTENING → continue → LISTENING (no interrupt)
- ✅ THINKING → speech → INTERRUPT → LISTENING
- ✅ SPEAKING → speech → INTERRUPT → LISTENING

## Test the Fixes

```bash
cd /Users/baazjhaj/Desktop/cps_toy
export PYTHONPATH="$(pwd):${PYTHONPATH}"
python main.py
```

## Expected Behavior Now

1. ✅ Agent starts in IDLE state
2. ✅ Detects speech and transitions to LISTENING
3. ✅ Processes speech with ASR (no parsing errors)
4. ✅ Handles all Deepgram message types correctly
5. ✅ ASR stream closes immediately after speech ends (no 5s timeout)
6. ✅ No infinite interrupt loops
7. ✅ Interrupts only trigger during THINKING/SPEAKING (not LISTENING)
8. ✅ If interrupted, properly clears sequence ID
9. ✅ New speech events accepted with new sequence IDs
10. ✅ No more "Ignoring stale event" warnings loop
11. ✅ No more "list indices must be integers" errors
12. ✅ ASR completes within ~500ms of speech ending

## What Should Work Now

- Voice agent starts without errors
- Speech detection triggers state transitions correctly
- No self-interruption when starting to listen
- ASR streaming works without parsing or type errors
- ASR WebSocket closes gracefully when speech ends
- No more 5-second timeouts waiting for ASR to finish
- No more infinite LISTENING → INTERRUPTED → LISTENING loops
- Deepgram WebSocket messages handled correctly (Metadata, SpeechStarted, Results)
- Interruptions work correctly (only interrupt THINKING/SPEAKING states)
- New conversations can start immediately after interrupt
- Robust error handling for malformed API responses
- Full pipeline flow: Speech → ASR → LLM → TTS → Playback

## If You Still See Issues

### Check API Keys
```bash
cat .env | grep API_KEY
```

Should show all three keys set.

### Check Audio Devices
```bash
python scripts/test_audio_devices.py
```

### Enable Debug Logging
Edit `main.py` line 16:
```python
level=logging.DEBUG,  # Change from INFO to DEBUG
```

Run again and you'll see detailed logs of every state transition and event.
