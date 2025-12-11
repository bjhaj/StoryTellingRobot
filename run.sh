#!/bin/bash
# Simple run script for the voice agent

# Colors for output
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

echo -e "${GREEN}Starting Voice Agent...${NC}"

# Set PYTHONPATH to current directory
export PYTHONPATH="$(pwd):${PYTHONPATH}"

# Check if .env exists
if [ ! -f .env ]; then
    echo -e "${YELLOW}Warning: .env file not found${NC}"
    echo "Please copy .env.example to .env and add your API keys:"
    echo "  cp .env.example .env"
    echo "  nano .env"
    exit 1
fi

# Run the agent
python main.py
