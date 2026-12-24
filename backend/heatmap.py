# -*- coding: utf-8 -*-
"""热力图叠加图生成：将 32×32 异常响应网格放大并叠加到原图。

关键设计（第三轮修订）：
- **原图与响应层严格共用同一 448×448 坐标变换**，叠加图不包含图例、
  不包含峰值标记，保证叠加图与原图逐像素对齐、无水平/垂直偏移。
- 色标图例、最高响应位置标记改为**前端独立图层**渲染（见 frontend），
  不再拼进 PNG，从根本上消除「图例占位导致图像左移」的问题。
- 同一张图的两个模型（F0 与 ICLRA）使用**共同的 0 到最大值色标**，
  保证两张叠加图颜色可直接对比（不改算法，不改原始浮点分数）。
- 高响应位置仅作排查参考，不是像素级缺陷边界。

网格索引说明：
  内部网格形状 (32, 32)，行/列索引从 0 开始。
  「报告第 13 行第 19 列」（1 起始）对应内部索引 (row=12, col=18)。
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

GRID_SIZE = 32
DISPLAY_SIZE = 448  # 与推理尺寸一致，每个网格单元 = 14 px
CELL = DISPLAY_SIZE // GRID_SIZE  # 14


def _jet(x: np.ndarray) -> np.ndarray:
    """将 [0,1] 数组映射为 JET 色标 RGB 颜色（近似实现）。"""
    x = np.clip(x, 0.0, 1.0)
    r = np.clip(1.5 - np.abs(4.0 * x - 3.0), 0, 1)
    g = np.clip(1.5 - np.abs(4.0 * x - 2.0), 0, 1)
    b = np.clip(1.5 - np.abs(4.0 * x - 1.0), 0, 1)
    return np.stack([r, g, b], axis=-1)


def _normalize_grid(grid: np.ndarray, vmin: float, vmax: float) -> np.ndarray:
    """将网格线性映射到 [0,1]，使用给定的共同 vmin/vmax。"""
    if vmax - vmin > 1e-8:
        return np.clip((grid - vmin) / (vmax - vmin), 0.0, 1.0)
    return np.zeros_like(grid, dtype="float32")


def _render_overlay(image_path: str, grid_norm: np.ndarray,
                    alpha: float, brighten: float) -> Image.Image:
    """渲染单张叠加图（基于已归一化的网格），尺寸严格 448×448。

    返回的图片只包含「原图 + 热力叠加」，不含图例与峰值标记，
    保证与原图（同样 448×448 显示）逐像素对齐。
    """
    with Image.open(image_path) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        im = im.resize((DISPLAY_SIZE, DISPLAY_SIZE), Image.Resampling.BILINEAR)
        im = ImageOps.autocontrast(im, cutoff=1)
        base = np.asarray(im, dtype="float32") / 255.0
    base = np.clip(base * brighten, 0.0, 1.0)

    grid_big = np.kron(grid_norm, np.ones((CELL, CELL), dtype="float32"))
    color = _jet(grid_big)
    opacity = np.clip(grid_big, 0.0, 1.0)[..., None] * alpha

    blended = base * (1.0 - opacity) + color * opacity
    out = np.clip(blended * 255.0, 0, 255).astype("uint8")
    return Image.fromarray(out)


def save_overlays(image_path: str, grids: dict, out_dir: str,
                  alpha: float = 0.55, brighten: float = 1.6) -> dict:
    """为同一张图的两个模型生成共用色标的叠加图（448×448，无图例）。

    参数：
        image_path: 原图路径
        grids: {"F0": (32,32)数组, "ICLRA": (32,32)数组}
        out_dir: 输出目录
        alpha: 叠加透明度
        brighten: 原图提亮倍数（仅显示，不进入推理）

    返回：
        {"F0": 路径, "ICLRA": 路径, "vmin": ..., "vmax": ...,
         "peak_f0": (r,c), "peak_iclra": (r,c)}
    其中 peak 为内部 (row, col) 零基索引，前端负责转换为「报告第 r+1 行第 c+1 列」。
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    g_f0 = np.asarray(grids["F0"], dtype="float32").reshape(GRID_SIZE, GRID_SIZE)
    g_ic = np.asarray(grids["ICLRA"], dtype="float32").reshape(GRID_SIZE, GRID_SIZE)

    # 共同色标：0 到两模型的最大值（不改原始分数）
    vmax = float(max(g_f0.max(), g_ic.max()))
    vmin = 0.0

    n_f0 = _normalize_grid(g_f0, vmin, vmax)
    n_ic = _normalize_grid(g_ic, vmin, vmax)

    img_f0 = _render_overlay(image_path, n_f0, alpha, brighten)
    img_ic = _render_overlay(image_path, n_ic, alpha, brighten)

    item_id = Path(image_path).stem
    p_f0 = out_dir / f"{item_id}_F0.png"
    p_ic = out_dir / f"{item_id}_ICLRA.png"
    img_f0.save(p_f0, format="PNG")
    img_ic.save(p_ic, format="PNG")

    peak_f0 = divmod(int(np.argmax(g_f0)), GRID_SIZE)
    peak_ic = divmod(int(np.argmax(g_ic)), GRID_SIZE)
    return {
        "F0": str(p_f0),
        "ICLRA": str(p_ic),
        "vmin": vmin,
        "vmax": vmax,
        "peak_f0": peak_f0,
        "peak_iclra": peak_ic,
    }


# 兼容旧接口（单模型调用）
def save_overlay(image_path: str, grid: np.ndarray, out_path: str,
                 alpha: float = 0.55, normalize: bool = True,
                 brighten: float = 1.6) -> None:
    """兼容旧签名：为单模型生成叠加图（共用色标退化为此图自身 0~max）。"""
    grid = np.asarray(grid, dtype="float32").reshape(GRID_SIZE, GRID_SIZE)
    vmax = float(grid.max())
    n = _normalize_grid(grid, 0.0, vmax)
    img = _render_overlay(image_path, n, alpha, brighten)
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, format="PNG")
