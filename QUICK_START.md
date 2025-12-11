# Quick Start Guide

## 1. Setup Environment

```bash
# Create conda environment
conda env create -f environment.yml
conda activate voice_agent

# Or use pip
pip install -r requirements.txt
```

## 2. Configure API Keys

```bash
# Copy example config
cp .env.example .env

# Edit .env and add your keys
nano .env  # or use your favorite editor
```

Required keys:
- `DEEPGRAM_API_KEY` - Get from https://deepgram.com
- `GROQ_API_KEY` - Get from https://groq.com  
- `CARTESIA_API_KEY` - Get from https://cartesia.ai

## 3. Test Audio Devices

```bash
python scripts/test_audio_devices.py
```

This will:
- List all audio devices
- Test your microphone
- Test your speakers

## 4. Run the Agent

```bash
python main.py
```

You should see:
```
Real-Time Interruptible Voice Agent (Streaming)
======================================================================
Architecture:
  ASR: Deepgram Nova-2 (WebSocket streaming)
  LLM: Groq Llama-3.1-70B (SSE streaming)
  TTS: Cartesia Sonic (WebSocket streaming)
  VAD: WebRTC (real-time speech detection)

Expected latency:
  ASR partial: 300-500ms
  LLM first token: 50-150ms
  TTS first chunk: 150-250ms
  Interrupt: 50-150ms
======================================================================
Voice agent is running. Speak to interact.
```

## 5. Interact

- **Speak** to the agent
- Agent will respond with speech
- **Interrupt** by speaking while agent is talking (50-150ms response)
- Press **Ctrl+C** to stop

## Common Issues

### Import errors

```bash
export PYTHONPATH="${PYTHONPATH}:$(pwd)"
```

### No audio

```bash
# Check devices
python -m sounddevice

# Run test script
python scripts/test_audio_devices.py
```

### API errors

- Verify API keys in `.env`
- Check internet connection
- Review rate limits (Groq: 30 req/min on free tier)

## Project Structure

```
cps_toy/
├── main.py              # Run this
├── src/                 # All code here
│   ├── core/           # Events, state machine, config
│   ├── audio/          # Audio I/O, VAD
│   ├── clients/        # API clients (ASR, LLM, TTS)
│   └── agents/         # Voice agent orchestrator
├── docs/               # Documentation
├── examples/           # Usage examples
└── scripts/            # Utility scripts
```

## Next Steps

1. Read [README.md](README.md) for full documentation
2. Check [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for system design
3. See [examples/basic_usage.py](examples/basic_usage.py) for code examples
4. Review [docs/STREAMING_MIGRATION.md](docs/STREAMING_MIGRATION.md) for API details

## Performance

- **Total latency**: 500-900ms (speech to agent response)
- **Interrupt latency**: 50-150ms
- **Cost**: ~$0.56/hour (with Groq free tier)

Enjoy your real-time voice agent! 🎤
