# Real-Time Interruptible Voice Agent

Production-grade, event-driven voice agent with **50-150ms interrupt latency** using streaming APIs.

## Quick Start

```bash
# Install dependencies
pip install -r requirements.txt

# Configure API keys
cp .env.example .env
# Edit .env with your API keys

# Run
python main.py
```

## Features

✅ **Ultra-low latency**: 500-900ms total response time (3-6x faster than batch APIs)
✅ **Instant interruption**: 50-150ms interrupt response
✅ **Streaming ASR**: Deepgram WebSocket with partial results
✅ **Streaming LLM**: Groq with 50-150ms first token latency
✅ **Streaming TTS**: Cartesia WebSocket with chunked audio
✅ **Real-time VAD**: WebRTC for accurate speech detection
✅ **Event-driven**: Deterministic state machine with event sourcing
✅ **Production-ready**: Comprehensive error handling and latency monitoring

## Architecture

```
Speech Input → VAD → Deepgram (ASR) → Groq (LLM) → Cartesia (TTS) → Audio Output
                ↓                                                          ↑
            INTERRUPT ──────────────────────────────────────────────────────┘
            (50-150ms)
```

**Key Design:**
- Event-driven state machine
- WebSocket streaming for ASR/TTS
- SSE streaming for LLM
- Server-side cancellation on interrupt
- Sequence IDs prevent race conditions

## Project Structure

```
cps_toy/
├── main.py                      # Entry point
├── src/
│   ├── core/                    # Core system
│   │   ├── events.py           # Event system
│   │   ├── state_machine.py    # State machine
│   │   └── config.py           # Configuration
│   ├── audio/                   # Audio I/O
│   │   ├── audio_io.py         # Capture/playback
│   │   └── vad.py              # Voice detection
│   ├── clients/                 # API clients
│   │   ├── asr.py              # Deepgram
│   │   ├── llm.py              # Groq
│   │   └── tts.py              # Cartesia
│   └── agents/                  # Orchestrators
│       └── streaming.py        # Main agent
├── docs/                        # Documentation
├── tests/                       # Test suite
├── examples/                    # Usage examples
└── legacy/                      # Archived code
```

## Configuration

Set these environment variables in `.env`:

```bash
# Required API keys
DEEPGRAM_API_KEY=your_deepgram_key
GROQ_API_KEY=your_groq_key
CARTESIA_API_KEY=your_cartesia_key

# Optional
USE_WEBRTC_VAD=true  # Recommended
```

### Getting API Keys

- **Deepgram**: https://deepgram.com (free $200 credit)
- **Groq**: https://groq.com (free tier: 14.4K requests/day)
- **Cartesia**: https://cartesia.ai (pay-as-you-go)

## Performance

| Metric | Batch APIs (Old) | Streaming (New) | Improvement |
|--------|------------------|-----------------|-------------|
| ASR | 1-3s | 0.3-0.5s | **3-6x faster** |
| LLM first token | 1-2s | 0.05-0.15s | **10-20x faster** |
| TTS first chunk | 0.5-1s | 0.15-0.25s | **3-4x faster** |
| **Total** | **2.5-6s** | **0.5-0.9s** | **3-6x faster** |
| **Interrupt** | 0.5-2s | 0.05-0.15s | **10x faster** |

## Cost

**Per hour of conversation** (~50% speaking time):

| Component | Provider | Cost/hour |
|-----------|----------|-----------|
| ASR | Deepgram | $0.26 |
| LLM | Groq (free) | $0.00 |
| TTS | Cartesia | $0.30 |
| **Total** | | **$0.56/hour** |

## Documentation

- **[Architecture](docs/ARCHITECTURE.md)** - System design and components
- **[Streaming Migration](docs/STREAMING_MIGRATION.md)** - Detailed streaming setup guide
- **[Reorganization Status](REORGANIZATION_STATUS.md)** - Project structure

## Development

```bash
# Create conda environment
conda env create -f environment.yml
conda activate voice_agent

# Run tests
pytest tests/

# Check audio devices
python -m sounddevice
```

## Usage Example

```python
from src.agents import StreamingVoiceAgent
from src.core.config import VoiceAgentConfig

# Load configuration
config = VoiceAgentConfig.from_env()

# Create agent
agent = StreamingVoiceAgent(
    deepgram_api_key=config.deepgram.api_key,
    groq_api_key=config.groq.api_key,
    cartesia_api_key=config.cartesia.api_key,
    use_webrtc_vad=True,
)

# Start agent
await agent.start()
```

## Troubleshooting

### No audio input/output
```bash
python -m sounddevice  # List devices
```

### Import errors
```bash
# Ensure you're in project root
export PYTHONPATH="${PYTHONPATH}:$(pwd)"
```

### WebRTC VAD not available
```bash
pip install webrtcvad
# On Mac M1/M2:
conda install -c conda-forge webrtcvad
```

### API errors
- Verify API keys in `.env`
- Check rate limits (Groq: 30 req/min on free tier)
- Ensure internet connection

## Key Files

- **[main.py](main.py)** - Entry point with configuration
- **[src/agents/streaming.py](src/agents/streaming.py)** - Main orchestrator
- **[src/core/state_machine.py](src/core/state_machine.py)** - State machine logic
- **[src/clients/](src/clients/)** - API client implementations

## License

MIT

## Credits

Built with:
- [Deepgram](https://deepgram.com) - Streaming ASR
- [Groq](https://groq.com) - Ultra-fast LLM inference
- [Cartesia](https://cartesia.ai) - Low-latency TTS
