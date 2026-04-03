#!/bin/bash

# IR-S Attendance System Startup Script
# This script starts all three services for local development
# NO MANUAL SETUP REQUIRED - Auto-detects your local IP!

echo "🚀 Starting IR-S Attendance System..."
echo ""

# Activate virtual environment
if [ -d "venv" ]; then
    source venv/bin/activate
    echo "✅ Activated virtual environment"
else
    echo "⚠️  Warning: venv not found, using system Python"
fi

echo ""
echo "📋 Starting services..."
echo "   1. AI Server (Port 8001)"
echo "   2. Student App (Port 8002)"
echo "   3. Professor Dashboard (Port 8000)"
echo ""

# Function to start a service in background
start_service() {
    local name=$1
    local command=$2
    echo "▶️  Starting $name..."
    $command &
    local pid=$!
    echo "   PID: $pid"
    sleep 2
    if kill -0 $pid 2>/dev/null; then
        echo "   ✅ $name started successfully"
    else
        echo "   ❌ $name failed to start"
    fi
    echo ""
}

# Start services
start_service "AI Server" "python 2_gpu_server.py"
start_service "Student App" "python 3_student_app.py"
start_service "Professor Dashboard" "python 1_prof_dash.py"

echo "🎉 All services started!"
echo ""
echo "📱 Access from any device:"
echo "   - Local PC: http://localhost:8000"
echo "   - Same Network: Will auto-detect your IP"
echo ""
echo "Press Ctrl+C to stop all services"

# Wait for interrupt
trap 'echo ""; echo "🛑 Stopping all services..."; pkill -f "python.*1_prof_dash\|python.*2_gpu_server\|python.*3_student_app"; echo "✅ All services stopped"; exit 0' INT
wait