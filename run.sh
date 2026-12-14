#!/usr/bin/env bash

# Check if Python is installed
if ! command -v python3 &> /dev/null; then
    echo "Python 3 could not be found. Please install it first."
    exit 1
fi

echo "Starting the OmniLog Web Server..."

# Ensure we are in the correct directory (crucial for desktop shortcuts)
cd "$(dirname "$0")" || exit 1

# Run the server in the background
python3 server.py &
SERVER_PID=$!

# Trap Ctrl+C (SIGINT) or SIGTERM to cleanly stop the background Python server
cleanup() {
    echo 'Shutting down server...'
    if kill -0 "$SERVER_PID" 2>/dev/null; then
        kill "$SERVER_PID" 2>/dev/null
    fi
    exit 0
}
trap cleanup INT TERM

# Wait for the server to actually be ready (or abort early if server exits)
if ! python3 wait_for_server.py "$SERVER_PID"; then
    echo "[!] OmniLog server failed to start or exited early."
    wait "$SERVER_PID" 2>/dev/null
    exit 1
fi

# Open the default web browser (Ubuntu/Linux/Mac)
if command -v xdg-open &> /dev/null; then
    xdg-open "http://127.0.0.1:8085"
elif command -v open &> /dev/null; then
    open "http://127.0.0.1:8085"
else
    echo "Could not auto-open browser. Please manually go to http://127.0.0.1:8085"
fi

echo ""
echo "Web interface is now running in your browser!"
echo "Server PID: $SERVER_PID"
echo "Press [Ctrl+C] in this terminal to stop the web server when you are done."
echo ""

# Keep the script running so the user can use Ctrl+C
wait "$SERVER_PID"
