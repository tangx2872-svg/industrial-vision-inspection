# -*- coding: utf-8 -*-
"""全局配置加载。

从 models_config/config.json 读取配置；模型根目录通过配置指定，
支持中文路径。推理所需算法代码从原工程只读加载，不修改原始科研实验。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

# 项目根目录（backend/ 的上级）
ROOT = Path(__file__).resolve().parents[1]

CONFIG_PATH = ROOT / "models_config" / "config.json"


def load_config(path: Path = CONFIG_PATH) -> dict:
    with path.open(encoding="utf-8") as f:
        return json.load(f)


CONFIG = load_config()


def _resolve_path(p: str) -> Path:
    """将配置中的路径解析为绝对路径：
    - 绝对路径直接使用；
    - 相对路径（含 ..）相对项目根目录 ROOT 解析，避免依赖本机绝对路径。
    """
    path = Path(p)
    if not path.is_absolute():
        path = (ROOT / path).resolve()
    return path


# 模型根目录（原工程 ICLRA，只读）
MODEL_ROOT = _resolve_path(CONFIG["model_root"])

# 实验数据根目录（验证集选优补充实验，只读）
_experiment_cfg = CONFIG.get("experiment_root", "")
EXPERIMENT_ROOT = _resolve_path(_experiment_cfg) if _experiment_cfg else None

# 数据目录
DATA_DIR = (ROOT / CONFIG["storage"]["data_dir"]).resolve()


def ensure_dirs() -> None:
    for sub in ("images", "grids", "overlays"):
        (DATA_DIR / sub).mkdir(parents=True, exist_ok=True)


def ensure_model_root() -> None:
    """确保模型根目录存在并包含推理所需文件。"""
    required = [
        MODEL_ROOT / "src",
        MODEL_ROOT / "demo" / "adapter.npy",
        MODEL_ROOT / "demo" / "reference.npy",
    ]
    missing = [str(p) for p in required if not p.exists()]
    if missing:
        raise FileNotFoundError(
            "模型文件缺失，请检查 models_config/config.json 中 model_root 配置：\n"
            + "\n".join(missing)
        )


def get_model_root_on_syspath() -> None:
    """将模型根目录加入 sys.path，便于导入原工程 src 模块。"""
    root_str = str(MODEL_ROOT)
    if root_str not in sys.path:
        sys.path.insert(0, root_str)
