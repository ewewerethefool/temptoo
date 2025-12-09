#!/bin/bash
# Quick setup script for WebSocket Bridge
# Run this on the RPi4 to setup Python environment

set -e

echo "=== WebSocket Bridge Setup ==="
echo

# Check if we're in the right directory
if [ ! -f "requirements.txt" ]; then
    echo "Error: Run this script from the websocket/ directory"
    exit 1
fi

# Check Python version
echo "Checking Python version..."
python3 --version
if [ $? -ne 0 ]; then
    echo "Error: Python 3 not found. Install with: sudo apt install python3 python3-pip python3-venv"
    exit 1
fi

# Create virtual environment
if [ ! -d "venv" ]; then
    echo "Creating virtual environment..."
    python3 -m venv venv
else
    echo "Virtual environment already exists"
fi

# Activate virtual environment
echo "Activating virtual environment..."
source venv/bin/activate

# Upgrade pip
echo "Upgrading pip..."
pip install --upgrade pip

# Install dependencies
echo "Installing Python dependencies..."
pip install -r requirements.txt

echo
echo "=== Setup Complete ==="
echo
echo "Next steps:"
echo "1. Setup PostgreSQL + TimescaleDB (see README.md)"
echo "2. Run database setup script: psql ivegotthepower < sql/01_setup_timescaledb.sql"
echo "3. Edit config.yaml with your settings"
echo "4. Test the bridge: source venv/bin/activate && python -m bridge.bridge"
echo "5. Setup systemd service for auto-start (see README.md)"
echo
