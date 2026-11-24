#!/bin/bash
cd "$(dirname "$0")"

# Source user shell configuration if present
if [ -f "$HOME/.zshrc" ]; then
    source "$HOME/.zshrc" 2>/dev/null
fi

# Locate Python environment
if [ -f "$HOME/.venvs/orion/bin/python" ]; then
    PYTHON_EXEC="$HOME/.venvs/orion/bin/python"
elif [ -n "$VIRTUAL_ENV" ] && [ -f "$VIRTUAL_ENV/bin/python" ]; then
    PYTHON_EXEC="$VIRTUAL_ENV/bin/python"
elif [ -f "$(pwd)/.venv/bin/python" ]; then
    PYTHON_EXEC="$(pwd)/.venv/bin/python"
elif command -v python3 >/dev/null 2>&1; then
    PYTHON_EXEC="$(command -v python3)"
else
    PYTHON_EXEC="python"
fi

echo "========================================="
echo "🤖 INITIALIZING FRIDAY MASTER SYSTEM..."
echo "========================================="

# Kill any lingering instances to prevent ghost processes
pkill -f "voice.voice_loop" 2>/dev/null
pkill -f "study.run_study" 2>/dev/null
pkill -f "desktop.run" 2>/dev/null

echo "🎙️ Starting FRIDAY Voice & Terminal Engine..."
echo "========================================="
echo "✅ FRIDAY IS FULLY ONLINE (Terminal Mode)!"
echo "Speak into your mic or type directly in this terminal."
echo "Press [Ctrl+C] to gracefully shut down."
echo "========================================="

# Execute FRIDAY in the foreground so the terminal listener can receive user text
exec "$PYTHON_EXEC" -m voice.voice_loop
