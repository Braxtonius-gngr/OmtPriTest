#!/usr/bin/env bash
set -e; cd "$(dirname "$0")"
export DATA_DIR="${DATA_DIR:-/root/omt-data}"; mkdir -p "$DATA_DIR/hf" out
export HF_HOME="$DATA_DIR/hf" HF_HUB_ENABLE_HF_TRANSFER=1
python3 -m venv .venv; source .venv/bin/activate
pip install -U pip
pip install torch torchvision --index-url https://download.pytorch.org/whl/cu124   # match your CUDA: cu118/cu121/cu124
pip install -r requirements.txt
pip install -U "huggingface_hub[cli]" hf_transfer
touch backend/__init__.py
echo "OK. Start: source .venv/bin/activate && export HF_HOME=$DATA_DIR/hf && uvicorn backend.app:app --host 0.0.0.0 --port 8000"
