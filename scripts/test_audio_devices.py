#!/usr/bin/env python3
"""
Test audio devices for the voice agent.
Verifies microphone input and speaker output.
"""

import sounddevice as sd
import numpy as np

def list_devices():
    """List all available audio devices."""
    print("=" * 70)
    print("Available Audio Devices")
    print("=" * 70)
    print(sd.query_devices())
    print()

def test_microphone(duration=3, sample_rate=16000):
    """Test microphone input."""
    print("=" * 70)
    print(f"Testing microphone (recording {duration} seconds)...")
    print("=" * 70)
    
    try:
        recording = sd.rec(
            int(duration * sample_rate),
            samplerate=sample_rate,
            channels=1,
            dtype=np.float32
        )
        sd.wait()
        
        # Check if we got audio
        max_amplitude = np.max(np.abs(recording))
        print(f"✓ Recording complete")
        print(f"  Max amplitude: {max_amplitude:.4f}")
        
        if max_amplitude < 0.001:
            print("  ⚠️  WARNING: Very low audio level. Check microphone.")
        else:
            print(f"  ✓ Microphone working!")
            
    except Exception as e:
        print(f"✗ Microphone test failed: {e}")

def test_speaker(duration=1, sample_rate=22050):
    """Test speaker output."""
    print()
    print("=" * 70)
    print(f"Testing speaker (playing {duration} second tone)...")
    print("=" * 70)
    
    try:
        # Generate 440Hz tone (A note)
        t = np.linspace(0, duration, int(duration * sample_rate))
        tone = 0.3 * np.sin(2 * np.pi * 440 * t)
        
        sd.play(tone, samplerate=sample_rate)
        sd.wait()
        
        print("✓ Speaker test complete")
        print("  Did you hear the tone? If yes, speaker is working!")
        
    except Exception as e:
        print(f"✗ Speaker test failed: {e}")

if __name__ == "__main__":
    print("\n🎤 Voice Agent Audio Device Test\n")
    
    list_devices()
    test_microphone()
    test_speaker()
    
    print()
    print("=" * 70)
    print("Tests complete!")
    print("=" * 70)
