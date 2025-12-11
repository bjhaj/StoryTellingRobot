# Legacy Code

This directory contains archived implementations that have been replaced by the streaming architecture.

## Archived Files

### `main_batch.py` (formerly `main.py`)
- Entry point for the batch API implementation
- Uses Hugging Face Inference API (high latency)
- **Replaced by**: `../main.py` (streaming version)

### `voice_agent_batch.py` (formerly `voice_agent.py`)
- Voice agent orchestrator for batch APIs
- Non-streaming ASR, LLM, TTS
- **Replaced by**: `../src/agents/streaming.py`

## Why These Were Replaced

The batch API implementation had unacceptable latency for real-time voice interaction:
- ASR: 1-3 seconds (no partial results)
- LLM: 1-2 seconds first token
- TTS: 500-1000ms (batch only)
- **Total latency**: 2.5-6 seconds

The new streaming implementation achieves:
- ASR partial results: 300-500ms
- LLM first token: 50-150ms
- TTS first chunk: 150-250ms
- **Total latency**: 500-900ms (3-6x faster)

## When to Use These Files

**Do NOT use** for production. These are kept only for:
- Historical reference
- Understanding migration from batch → streaming
- Fallback testing if streaming APIs are unavailable

## Migration Guide

See `../docs/STREAMING_MIGRATION.md` for how to migrate from batch to streaming APIs.
