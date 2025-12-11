# Repository Reorganization Status

## ✅ Completed

1. **Directory structure created**
   - `src/` with subdirectories: `core/`, `audio/`, `clients/`, `agents/`, `utils/`
   - `legacy/` for archived code
   - `docs/` for documentation
   - `tests/` with `unit/`, `integration/`, `mocks/`
   - `examples/`, `scripts/`, `benchmarks/`
   - All `__init__.py` files created

2. **Legacy code archived**
   - `main.py` → `legacy/main_batch.py`
   - `voice_agent.py` → `legacy/voice_agent_batch.py`
   - `legacy/README.md` created explaining why files were archived

3. **Core files organized**
   - `events.py` → `src/core/events.py`
   - `state_machine.py` → `src/core/state_machine.py`
   - NEW: `src/core/config.py` - Comprehensive configuration management

4. **Audio files organized**
   - `audio.py` → `src/audio/audio_io.py`
   - `vad.py` → `src/audio/vad.py`

5. **Client base class created**
   - NEW: `src/clients/base.py` - Cancellable Task base class

## ⏳ In Progress

The following files need to be created by extracting from `api_clients.py`:

### `src/clients/asr.py`
Extract `DeepgramASRClient` class (lines 60-183 of api_clients.py)

**Imports needed:**
```python
import asyncio
import logging
import json
import time
from typing import AsyncIterator, Optional, Callable
import aiohttp
import numpy as np

from .base import CancellableTask
```

### `src/clients/llm.py`
Extract `GroqLLMClient` class (lines 186-306 of api_clients.py)

**Imports needed:**
```python
import asyncio
import logging
import json
import time
from typing import AsyncIterator
import aiohttp

from .base import CancellableTask
```

### `src/clients/tts.py`
Extract `CartesiaTTSClient` class (lines 309-460 of api_clients.py)

**Imports needed:**
```python
import asyncio
import logging
import json
import base64
import time
from typing import AsyncIterator
import aiohttp
import numpy as np

from .base import CancellableTask
```

### `src/clients/__init__.py`
```python
from .base import CancellableTask
from .asr import DeepgramASRClient
from .llm import GroqLLMClient
from .tts import CartesiaTTSClient

__all__ = [
    "CancellableTask",
    "DeepgramASRClient",
    "GroqLLMClient",
    "CartesiaTTSClient",
]
```

## 🔄 Next Steps

### 1. Complete client extraction
```bash
# Manually extract or run script to split api_clients.py into:
# - src/clients/asr.py
# - src/clients/llm.py
# - src/clients/tts.py
```

### 2. Move voice agent
```bash
cp voice_agent_streaming.py src/agents/streaming.py
```

### 3. Create new main.py
```bash
cp main_streaming.py main.py
```

### 4. Update all imports in main.py
Change:
```python
from voice_agent_streaming import StreamingVoiceAgent
```
To:
```python
from src.agents.streaming import StreamingVoiceAgent
from src.core.config import VoiceAgentConfig
```

### 5. Update imports in src/agents/streaming.py
Change:
```python
from events import EventBus, Event, EventType, generate_sequence_id
from state_machine import StateMachine, AgentState
from audio import AudioCapture, AudioPlayback
from vad import VoiceActivityDetector, WebRTCVAD
from api_clients import DeepgramASRClient, GroqLLMClient, CartesiaTTSClient
```
To:
```python
from src.core.events import EventBus, Event, EventType, generate_sequence_id
from src.core.state_machine import StateMachine, AgentState
from src.audio.audio_io import AudioCapture, AudioPlayback
from src.audio.vad import VoiceActivityDetector, WebRTCVAD
from src.clients import DeepgramASRClient, GroqLLMClient, CartesiaTTSClient
```

### 6. Reorganize documentation
```bash
mv ARCHITECTURE.md docs/
mv README_STREAMING.md docs/STREAMING_MIGRATION.md
```

### 7. Create new root README.md
See template in plan above.

### 8. Add basic tests
Create `tests/unit/test_events.py`, `tests/unit/test_state_machine.py`

### 9. Create utility scripts
- `scripts/setup_api_keys.sh`
- `scripts/test_audio_devices.py`
- `scripts/validate_config.py`

### 10. Create examples
- `examples/basic_usage.py`
- `examples/custom_vad.py`

## Manual Steps Required

Due to complexity, the following should be done carefully:

1. **Extract API clients**: Split `api_clients.py` into 3 files
2. **Update imports**: Find and replace imports across all files
3. **Test after each change**: Ensure nothing breaks

## Recommended Approach

```bash
# 1. Create a new branch
git checkout -b reorganize-structure

# 2. Complete the file moves (use the commands above)

# 3. Update imports systematically (one file at a time)

# 4. Test that imports work
python -c "from src.core.events import Event; print('OK')"

# 5. Test that main.py works
python main.py --help  # or similar test

# 6. Commit changes
git add .
git commit -m "Reorganize project structure into src/ layout"
```

## Current File Locations

### Active Files (will use new structure)
- ✅ `src/core/events.py`
- ✅ `src/core/state_machine.py`
- ✅ `src/core/config.py` (NEW)
- ✅ `src/audio/audio_io.py`
- ✅ `src/audio/vad.py`
- ✅ `src/clients/base.py` (NEW)
- ⏳ `src/clients/asr.py` (TODO)
- ⏳ `src/clients/llm.py` (TODO)
- ⏳ `src/clients/tts.py` (TODO)
- ⏳ `src/agents/streaming.py` (TODO - copy from voice_agent_streaming.py)
- ⏳ `main.py` (TODO - copy from main_streaming.py)

### Root Files (keep as-is)
- `requirements.txt`
- `environment.yml`
- `.env.example`
- `.gitignore`

### Documentation (to reorganize)
- ⏳ `docs/ARCHITECTURE.md` (move from root)
- ⏳ `docs/STREAMING_MIGRATION.md` (rename from README_STREAMING.md)
- ⏳ `README.md` (rewrite for new structure)

### Legacy Files (archived)
- ✅ `legacy/main_batch.py`
- ✅ `legacy/voice_agent_batch.py`
- ✅ `legacy/README.md`
- ⏳ `legacy/api_clients_batch.py` (TODO - copy old classes from api_clients.py)
