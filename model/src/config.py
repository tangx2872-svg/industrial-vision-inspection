"""可用环境变量覆盖 PyTorch Hub 缓存路径。"""
import os
from pathlib import Path
import torch

ROOT = Path(__file__).resolve().parents[1]
HUB = ROOT/"backbone" if (ROOT/"backbone").is_dir() else Path(torch.hub.get_dir())
DINOV2_SRC_PATH = os.getenv("DINO_SRC", str(HUB / "facebookresearch_dinov2_main"))
DINOV2_WEIGHT_PATH = os.getenv("DINO_WEIGHT", str(HUB / "checkpoints/dinov2_vitb14_pretrain.pth"))


def backbone(device):
    from .feature_extractor import load_dinov2
    if not Path(DINOV2_WEIGHT_PATH).is_file() or not (Path(DINOV2_SRC_PATH)/"dinov2").is_dir():
        raise FileNotFoundError("请配置 DINO_SRC 和 DINO_WEIGHT，或先运行 python setup_model.py")
    return load_dinov2(DINOV2_WEIGHT_PATH, device)
