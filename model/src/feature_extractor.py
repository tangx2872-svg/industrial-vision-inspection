# -*- coding: utf-8 -*-
"""特征提取模块：冻结 DINOv2 局部特征提取。

加载预训练的 DINOv2 ViT-B/14，冻结其参数，提取最后一层经 LayerNorm 处理的
patch token 作为局部特征。448×448 输入 -> 32×32 特征网格，每个位置 768 维。
"""
from __future__ import annotations

import numpy as np
import torch

# 局部位置数与特征维度
N_PATCH = 1024   # 32×32
D = 768          # DINOv2-B 隐藏维度

# DINOv2 权重文件路径（可配置，见 config.py）



def load_dinov2(weight_path: str, dev: torch.device):
    """加载预训练的 DINOv2 ViT-B/14 模型（离线加载本地权重）。

    参数：
        weight_path: 本地预训练权重文件路径（dinov2_vitb14_pretrain.pth）
        dev: 目标设备

    返回：
        处于 eval 模式、已冻结参数的 DINOv2-B 模型
    """


    # 本地加载 DINOv2 源码（facebookresearch/dinov2 的 hub 目录）
    import sys
    from src import config
    if config.DINOV2_SRC_PATH not in sys.path:
        sys.path.insert(0, config.DINOV2_SRC_PATH)
    from dinov2.hub.backbones import dinov2_vitb14

    # 先不自动下载，手动加载本地权重
    model = dinov2_vitb14(pretrained=False)
    state = torch.load(weight_path, map_location="cpu", weights_only=True)
    model.load_state_dict(state, strict=True)
    model.eval()
    # 冻结主干：不更新任何参数
    freeze_backbone(model)

    return model


def freeze_backbone(model):
    """冻结模型全部参数。"""
    for p in model.parameters():
        p.requires_grad_(False)


def forward_frozen_batch(model, tensors: np.ndarray, dev: torch.device,
                         chunk: int = 8) -> np.ndarray:
    """冻结前向：批量提取局部 patch token 特征。

    参数：
        model: 冻结的 DINOv2 模型
        tensors: 输入图像张量，形状 (N, 3, 448, 448)，numpy float32
        dev: 目标设备
        chunk: 每批处理的图像数（控制显存占用）

    返回：
        局部特征，形状 (N, 1024, 768)，numpy float32
    """
    N = tensors.shape[0]
    out = np.empty((N, N_PATCH, D), dtype="float32")
    model = model.to(dev)
    with torch.inference_mode():
        for i in range(0, N, chunk):
            t = torch.from_numpy(tensors[i:i + chunk]).to(dev)
            # n=1 取最后一层；norm=True 表示经 LayerNorm 处理；[0] 去掉 CLS token
            feat = model.get_intermediate_layers(t, n=1, norm=True)[0]
            out[i:i + chunk] = feat.float().cpu().numpy()
    return out


