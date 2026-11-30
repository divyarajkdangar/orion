#!/bin/bash
# ORION voice engine setup. Run once on a new Mac (Apple Silicon):  bash ~/Desktop/orion/setup_voice.sh
# Creates ~/.orion_voice/venv (Python 3.12) with the speech packages and downloads the models
# (about 3 GB in total, kept in ~/.cache/huggingface). The bridge starts the engine by itself afterwards.
set -e
if [ "$(sysctl -n hw.optional.arm64 2>/dev/null)" != "1" ]; then     # also right inside a Rosetta terminal
  echo "The voice engine needs a Mac with Apple Silicon (M1 or later). You can still type to ORION."
  exit 1
fi
DIR="$HOME/.orion_voice"
mkdir -p "$DIR"
if ! command -v uv >/dev/null 2>&1; then
  echo "Installing uv (Python package manager)..."
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$PATH"
fi
[ -x "$DIR/venv/bin/python" ] || uv venv "$DIR/venv" --python 3.12
PY="$DIR/venv/bin/python"
# versions verified working together on 2026-11-26 (Apple Silicon, macOS 27)
uv pip install --python "$PY" "websockets==17.4" numpy soundfile scipy "onnxruntime==1.32.0" "silero-vad==6.3" \
  "mlx-audio==0.6.8" "parakeet-mlx==0.7.0" "mlx-whisper==0.4.3" "ptts==0.7.1" "misaki[en]" pip
"$PY" -m spacy download en_core_web_sm >/dev/null 2>&1 || true     # only needed for the Kokoro fallback voices
echo "Downloading the speech models (first run only)..."
"$PY" - <<'EOF'
import numpy as np
import ptts
ptts.TTS("hf://gradium/phonon-31m-en", lang="en", quant="q8").synth("Ready.", voice="Edwin")
from parakeet_mlx import from_pretrained
from_pretrained("mlx-community/parakeet-tdt-0.6b-v2")
from mlx_audio.vad import load
load("mlx-community/smart-turn-v3").predict_endpoint(np.zeros(16000, dtype=np.float32), sample_rate=16000)
print("voice models ready")
EOF
echo "Done. Open orion.app: the voice engine starts with it (log: ~/.orion_voice.log)."
