#!/usr/bin/env bash
# Runs the voice agent inside tmux, so it (and any Qwen Code build) keeps going when the SSH connection drops.
#
#   bash agent/run_detached.sh [me3_voice.py options]     # e.g. --save-turns
#   tmux attach -t delta                                  # after a reconnect: back to the agent
#
# Window "agent": python agent/me3_voice.py; window "live": python agent/live_view.py.
# In tmux: Ctrl+B then N switches window, Ctrl+B then D leaves it running (detach).
# Ctrl+C in the agent window stops the agent as usual; `tmux kill-session -t delta` closes everything.
set -e
KIT="$(cd "$(dirname "$0")/.." && pwd)"
VENV=/home/heydelta/ME3/ME3/bin/activate
SESSION=delta

if ! command -v tmux >/dev/null; then
    echo "tmux is not installed: sudo apt install -y tmux" >&2
    exit 1
fi
if tmux has-session -t "$SESSION" 2>/dev/null; then
    echo "The agent is already running in tmux; attaching (Ctrl+B then D to leave it running)."
    exec tmux attach -t "$SESSION"
fi

ACT=""
[ -f "$VENV" ] && ACT="source $VENV && "
ARGS=$(printf ' %q' "$@")
tmux new-session -d -s "$SESSION" -n agent -c "$KIT"
tmux send-keys -t "$SESSION:agent" "${ACT}python agent/me3_voice.py${ARGS}" C-m
tmux new-window -t "$SESSION" -n live -c "$KIT"
tmux send-keys -t "$SESSION:live" "${ACT}python agent/live_view.py" C-m
tmux select-window -t "$SESSION:agent"
exec tmux attach -t "$SESSION"
