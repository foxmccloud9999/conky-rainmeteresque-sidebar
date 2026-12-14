#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
STATE_DIR="/tmp/conky-rainmeteresque-sidebar"

stop_pid() {
    local pid="$1"
    if [[ "$pid" =~ ^[0-9]+$ ]] && [[ "$pid" != "$$" ]] && [[ "$pid" != "$PPID" ]] && kill -0 "$pid" 2>/dev/null; then
        kill "$pid" 2>/dev/null || true
        for _ in 1 2 3 4 5; do
            kill -0 "$pid" 2>/dev/null || break
            sleep 0.1
        done
        if kill -0 "$pid" 2>/dev/null; then
            kill -9 "$pid" 2>/dev/null || true
        fi
    fi
}

stop_pid_file() {
    local pid_file="$1"
    if [[ -f "$pid_file" ]]; then
        local pid
        pid="$(cat "$pid_file" 2>/dev/null || true)"
        stop_pid "$pid"
        rm -f "$pid_file"
    fi
}

stop_pid_file "$STATE_DIR/conky.pid"
stop_pid_file "$STATE_DIR/collector.pid"

# Clean up any leftover instances belonging to this project directory
if command -v pgrep >/dev/null 2>&1; then
    while IFS= read -r pid; do
        stop_pid "$pid"
    done < <(pgrep -f "$SCRIPT_DIR/(conky\.conf|scripts/collector\.py)" 2>/dev/null || true)
fi
