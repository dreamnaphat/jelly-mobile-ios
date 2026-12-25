"""models/typhoon-asr-qwen-1.7b-ctx (transformers) -> the layout mlx-audio loads, bf16 and 8-bit.

    .venv/bin/python scripts/convert_typhoon.py
Config and tokenizer files come from Jelly's copy of the base model, Qwen3-ASR-1.7B (read only).
"""
import json, shutil
from pathlib import Path
import mlx.core as mx
import mlx.nn as nn
from mlx.utils import tree_flatten
import mlx_audio.stt.models.base  # noqa: F401
from mlx_audio.stt.utils import load_model

M = Path(__file__).resolve().parents[1] / "models"
SRC, BASE = M / "typhoon-asr-qwen-1.7b-ctx", Path("/Users/dream2/projects/jelly/models/qwen3-asr-1.7b-bf16")
BF16, Q8 = M / "typhoon-asr-1.7b-mlx-bf16", M / "typhoon-asr-1.7b-mlx-8bit"


def rename(k):
    k = k.removeprefix("model.").replace("multi_modal_projector.linear_", "audio_tower.proj")
    return k.replace("language_model.", "model.", 1) if k.startswith("language_model.") else k


def save(folder, weights, config):
    folder.mkdir(exist_ok=True)
    for f in BASE.iterdir():
        if f.is_file() and f.suffix != ".safetensors" and f.name not in ("config.json", "model.safetensors.index.json", "README.md"):
            shutil.copy(f, folder / f.name)
    (folder / "config.json").write_text(json.dumps(config, indent=2))
    mx.save_safetensors(str(folder / "model.safetensors"), weights, metadata={"format": "mlx"})


base = mx.load(str(next(BASE.glob("*.safetensors"))))
new = {rename(k): v for k, v in mx.load(str(SRC / "model.safetensors")).items()}
new = {k: v.transpose(0, 2, 3, 1) if "conv2d" in k and v.ndim == 4 else v for k, v in new.items()}
assert new.keys() == base.keys() and all(new[k].shape == base[k].shape for k in base)
config = json.loads((BASE / "config.json").read_text())
save(BF16, new, config)
m = load_model(str(BF16))
nn.quantize(m, 64, 8, class_predicate=lambda p, x: hasattr(x, "to_quantized") and m.model_quant_predicate(p, x))
save(Q8, dict(tree_flatten(m.parameters())), {**config, "quantization": {"group_size": 64, "bits": 8}})
print({p.name: round(sum(f.stat().st_size for f in p.iterdir()) / 1e9, 2) for p in (BF16, Q8)}, "GB")
