#!/usr/bin/env bash
# omt.sh: one entry point for the Open Model Test box.
#   bash omt.sh setup      venv + deps (first run, or after requirements change)
#   bash omt.sh start      start the server in tmux session "omt-server"
#   bash omt.sh stop       stop it
#   bash omt.sh restart    stop + start (use after editing backend/ or installing packages)
#   bash omt.sh status     GPU, disk, server and tailnet URL at a glance
#   bash omt.sh logs       last 40 lines of server output
#   bash omt.sh smoke [ids]  one small request per model (needs one image in out/)
#   bash omt.sh autostart  start the server on every VM boot (user crontab, no sudo)
#   bash omt.sh check      syntax-check backend/*.py and frontend/app.js
set -euo pipefail
cd "$(dirname "$0")"
DATA_DIR="${DATA_DIR:-/mnt/models}"
export HF_HOME="$DATA_DIR/hf" HF_HUB_ENABLE_HF_TRANSFER=1
SESSION=omt-server PORT="${PORT:-8000}"
PY=.venv/bin/python

need_volume() {
  mountpoint -q "$DATA_DIR" || { echo "!! $DATA_DIR is not mounted: models would re-download. Attach the volume first."; exit 1; }
}
running() { tmux has-session -t "$SESSION" 2>/dev/null; }
url() {
  local h; h=$(tailscale status --json 2>/dev/null | "$PY" -c 'import sys,json;print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))' 2>/dev/null || true)
  echo "http://${h:-<tailscale-down>}:$PORT"
}

case "${1:-status}" in
  setup)
    need_volume; mkdir -p "$HF_HOME" out logs
    [ -d .venv ] || python3 -m venv .venv
    "$PY" -m pip install -q -U pip
    "$PY" -m pip install -q torch torchvision --index-url https://download.pytorch.org/whl/cu124
    "$PY" -m pip install -q -r requirements.txt "huggingface_hub[cli]" hf_transfer
    "$PY" -c "import torch;print('torch',torch.__version__,'cuda',torch.cuda.is_available())"
    echo "setup OK -> bash omt.sh start" ;;
  start)
    need_volume
    if running; then echo "already running: $(url)"; exit 0; fi
    mkdir -p logs
    tmux new-session -d -s "$SESSION"
    tmux send-keys -t "$SESSION" "cd $PWD && export $(grep -v ^# omt.env 2>/dev/null | xargs) HF_HOME=$HF_HOME HF_HUB_ENABLE_HF_TRANSFER=1 && .venv/bin/uvicorn backend.app:app --host 0.0.0.0 --port $PORT 2>&1 | tee -a logs/server.log" C-m
    for _ in $(seq 30); do curl -sf "localhost:$PORT/api/models" >/dev/null && break; sleep 1; done
    curl -sf "localhost:$PORT/api/models" >/dev/null && echo "up: $(url)" || echo "not answering yet: bash omt.sh logs" ;;
  stop)
    running && tmux kill-session -t "$SESSION" && echo stopped || echo "not running" ;;
  restart) bash "$0" stop || true; bash "$0" start ;;
  status)
    nvidia-smi --query-gpu=name,memory.used,memory.total --format=csv,noheader 2>/dev/null || echo "GPU: nvidia-smi failed"
    df -h "$DATA_DIR" 2>/dev/null | tail -1
    if running && curl -sf "localhost:$PORT/api/models" >/dev/null; then echo "server: up  $(url)"; else echo "server: down"; fi ;;
  logs) tail -n 40 logs/server.log 2>/dev/null || tmux capture-pane -pt "$SESSION" | tail -n 40 ;;
  smoke) shift; OMT_API="http://localhost:$PORT" "$PY" scripts/smoke_test.py "$@" ;;
  autostart)
    line="@reboot sleep 30 && bash $PWD/omt.sh start >> $PWD/logs/boot.log 2>&1"
    ( crontab -l 2>/dev/null | grep -v 'omt.sh start'; echo "$line" ) | crontab -
    echo "added to crontab: $line" ;;
  check)
    rc=0
    "$PY" -m py_compile backend/*.py scripts/*.py prep_captions.py && echo "python OK" || rc=1
    /mnt/models/.tools/bin/python -c "
import quickjs,json,glob,sys
bad=0
for p in sorted(glob.glob('frontend/*.js')):
    try: quickjs.Context().eval('new Function('+json.dumps(open(p).read())+')')
    except Exception as e: print('!!',p,str(e).strip().splitlines()[0] if str(e).strip() else e); bad=1
sys.exit(bad)" && echo "frontend JS OK" || rc=1
    exit $rc ;;
  *) sed -n '2,12p' "$0"; exit 1 ;;
esac
