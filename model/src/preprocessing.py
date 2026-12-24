# -*- coding: utf-8 -*-
"""图像预处理模块：缩放、归一化、光度变换。

本模块实现 ICLRA 方法的图像预处理流程，对应原论文中的图像尺寸调整、
ImageNet 归一化，以及用于构造训练信号的亮度/对比度/Gamma 光度变换。

图像路径来自 manifest.csv。非方形输入统一缩放至 448 × 448。
"""
from __future__ import annotations

import numpy as np
import torch
import torchvision.transforms as T
from PIL import Image

# ImageNet 通道均值与标准差（用于归一化）
IMAGENET_MEAN = [0.485, 0.456, 0.406]
IMAGENET_STD = [0.229, 0.224, 0.225]

# 光度变换强度系数与类型
AUG_LEVELS = [0.85, 1.15]
AUG_FAMILIES = ["brightness", "contrast", "gamma"]
# 6 种光度变体：亮度/对比度/gamma × {0.85, 1.15}
AUG_LIST = [(f, lv) for f in AUG_FAMILIES for lv in AUG_LEVELS]


def _aug(t: torch.Tensor, family: str, level: float) -> torch.Tensor:
    """对张量图像 t（值域 [0,1]）施加单类光度变换。

    参数：
        t: 输入张量，形状 (C, H, W)，值域 [0, 1]
        family: 变换类型，取 "brightness" / "contrast" / "gamma"
        level: 变换强度系数 a

    返回：
        变换后的张量，值域仍为 [0, 1]
    """
    if family == "brightness":
        # 亮度：整体乘以系数
        return (t * level).clamp(0.0, 1.0)
    if family == "contrast":
        # 对比度：围绕 0.5 缩放
        return ((t - 0.5) * level + 0.5).clamp(0.0, 1.0)
    if family == "gamma":
        # Gamma：t^(1/level)，注意底数下限避免负值/零值问题
        return t.clamp(min=1e-6).pow(1.0 / level).clamp(0.0, 1.0)
    raise ValueError(f"未知的光度变换类型: {family}")


def _to_tensor(img: Image.Image) -> torch.Tensor:
    """PIL 图像 -> 448×448 浮点张量（双三次插值缩放 + ToTensor）。"""
    t = T.Compose([
        T.Resize((448, 448), interpolation=T.InterpolationMode.BICUBIC, antialias=True),
        T.ToTensor(),
    ])(img)
    return t


def _normalize(t: torch.Tensor) -> torch.Tensor:
    """ImageNet 通道归一化。"""
    return T.Normalize(mean=IMAGENET_MEAN, std=IMAGENET_STD)(t)


def prep_image(img: Image.Image, family: str | None = None,
               level: float | None = None, patch_size: int = 14) -> np.ndarray:
    """完整的图像预处理：缩放 -> (可选)光度变换 -> 归一化 -> 对齐 patch。

    参数：
        img: 输入的 RGB PIL 图像
        family: 可选的光度变换类型（None 表示不施加变换）
        level: 光度变换强度系数（family 非空时必需）
        patch_size: patch 尺寸，用于将图像裁剪为 patch 的整数倍

    返回：
        预处理后的 numpy 数组，形状 (3, 448, 448)，float32
    """
    t = _to_tensor(img)
    if family is not None:
        t = _aug(t, family, level)
    t = _normalize(t)
    # 裁剪为 patch 尺寸的整数倍（448 恰好是 14 的整数倍，通常无需裁剪）
    t = t[:, :t.shape[1] - t.shape[1] % patch_size,
          :t.shape[2] - t.shape[2] % patch_size]
    return t.numpy().astype("float32")
