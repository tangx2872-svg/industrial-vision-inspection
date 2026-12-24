# -*- coding: utf-8 -*-
"""异常评分模块：正常记忆库构建 + 1-NN 最近邻异常评分。

评分流程：
    1. 提取正常参考图像的局部特征，L2 归一化后存入记忆库；
    2. 测试图像的局部特征 L2 归一化后，与记忆库做最大内积匹配；
    3. 局部异常距离 = 1 - 最大内积（截断 ≥ 0）；
    4. 图像级异常分数 = 所有局部异常距离的最大值。
"""
from __future__ import annotations

import numpy as np
import torch

N_PATCH = 1024
BANK_CHUNK = 65536   # 分块矩阵乘法的块大小（控制显存）


def anomaly_map(bank_f: np.ndarray, feat: np.ndarray, dev: torch.device) -> np.ndarray:
    """计算单张图像的局部异常响应图（用于可视化）。

    参数：
        bank_f: 记忆库，形状 (Q, 768)
        feat: 单张图像的局部特征，形状 (1024, 768)
        dev: 设备

    返回：
        局部异常距离，形状 (1024,)，可 reshape 为 32×32 得到异常响应图
    """
    bank_t = torch.from_numpy(bank_f).to(dev)
    tt = torch.from_numpy(feat).to(dev)
    best = None
    with torch.inference_mode():
        for k in range(0, bank_t.shape[0], BANK_CHUNK):
            sim = tt @ bank_t[k:k + BANK_CHUNK].T
            m = sim.max(dim=1).values
            best = m if best is None else torch.maximum(best, m)
        dist = (1.0 - best).clamp_min(0.0)
    return dist.cpu().numpy().astype("float32")
