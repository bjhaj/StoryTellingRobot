# Complete Setup and Run Instructions

## Problem: Import Errors

If you see `ModuleNotFoundError: No module named 'events'`, this is because Python needs to know where to find the `src/` directory.

## Solution: 3 Easy Fixes

### Fix 1: Set PYTHONPATH (Recommended)

```bash
# Navigate to project directory
cd /Users/baazjhaj/Desktop/cps_toy

# Set Python path to include current directory
export PYTHONPATH="${PYTHONPATH}:$(pwd)"

# Now run the agent
python main.py
```

### Fix 2: Run as Module

```bash
cd /Users/baazjhaj/Desktop/cps_toy

# Run as a Python module
python -m main
```

### Fix 3: Add to .bashrc/.zshrc (Permanent)

Add to your shell config file (`~/.bashrc` or `~/.zshrc`):

```bash
# Add to ~/.zshrc (Mac) or ~/.bashrc (Linux)
export PYTHONPATH="${PYTHONPATH}:/Users/baazjhaj/Desktop/cps_toy"
```

Then reload:
```bash
source ~/.zshrc  # or source ~/.bashrc
```

## Complete Setup Steps

### 1. Install Dependencies

```bash
cd /Users/baazjhaj/Desktop/cps_toy

# Option A: Conda (recommended)
conda env create -f environment.yml
conda activate voice_agent

# Option B: pip
pip install -r requirements.txt
```

### 2. Configure API Keys

```bash
# Copy example
cp .env.example .env

# Edit with your keys
nano .env
```

Add:
```
DEEPGRAM_API_KEY=your_deepgram_key
GROQ_API_KEY=your_groq_key
CARTESIA_API_KEY=your_cartesia_key
USE_WEBRTC_VAD=true
```

### 3. Set Python Path

```bash
export PYTHONPATH="${PYTHONPATH}:$(pwd)"
```

### 4. Test Imports

```bash
# Test that imports work
python -c "from src.core.events import Event; print('✓ Imports working!')"
```

### 5. Test Audio (Optional)

```bash
python scripts/test_audio_devices.py
```

### 6. Run the Agent

```bash
python main.py
```

## Troubleshooting

### Still Getting Import Errors?

Try running from the project root:

```bash
cd /Users/baazjhaj/Desktop/cps_toy
export PYTHONPATH="$(pwd):${PYTHONPATH}"
python main.py
```

### Check Python Path

```bash
python -c "import sys; print('\n'.join(sys.path))"
```

Should include `/Users/baazjhaj/Desktop/cps_toy`

### Verify File Structure

```bash
# Should see src/ directory
ls -la src/

# Should see all modules
find src/ -name "*.py" | sort
```

Expected output:
```
src/__init__.py
src/agents/__init__.py
src/agents/streaming.py
src/audio/__init__.py
src/audio/audio_io.py
src/audio/vad.py
src/clients/__init__.py
src/clients/asr.py
src/clients/base.py
src/clients/llm.py
src/clients/tts.py
src/core/__init__.py
src/core/config.py
src/core/events.py
src/core/state_machine.py
src/utils/__init__.py
```

## Quick Test Script

```bash
# Save as test_setup.sh
#!/bin/bash

echo "Testing voice agent setup..."
cd /Users/baazjhaj/Desktop/cps_toy
export PYTHONPATH="$(pwd):${PYTHONPATH}"

echo "1. Testing imports..."
python -c "from src.core.events import Event; print('✓ Events import OK')"
python -c "from src.clients import DeepgramASRClient; print('✓ Clients import OK')"
python -c "from src.agents import StreamingVoiceAgent; print('✓ Agent import OK')"

echo "2. Testing config..."
python -c "from src.core.config import VoiceAgentConfig; print('✓ Config import OK')"

echo ""
echo "✓ All imports successful!"
echo "Ready to run: python main.py"
```

Run it:
```bash
chmod +x test_setup.sh
./test_setup.sh
```

## One-Line Run Command

```bash
export PYTHONPATH="$(pwd):${PYTHONPATH}" && python main.py
```

## Alternative: Install as Package (Advanced)

```bash
cd /Users/baazjhaj/Desktop/cps_toy

# Create setup.py
cat > setup.py << 'SETUP'
from setuptools import setup, find_packages

setup(
    name="voice-agent",
    version="0.1.0",
    packages=find_packages(),
    install_requires=[
        "aiohttp>=3.9.0",
        "numpy>=1.21.0",
        "sounddevice>=0.4.6",
        "webrtcvad>=2.0.10",
        "python-dotenv>=1.0.0",
    ],
)
SETUP

# Install in development mode
pip install -e .

# Now imports work without PYTHONPATH
python main.py
```
