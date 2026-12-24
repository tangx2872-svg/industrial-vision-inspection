# -*- coding: utf-8 -*-
"""线性残差适配器模块（ICLRA 核心）。

实现光照一致性线性残差适配（ICLRA）的线性残差映射与双约束损失。

映射形式：g(z) = z + W z = (I + W) z
    - 恒等分支：直接传递输入特征 z
    - 线性修正分支：可学习矩阵 W 生成修正量 Wz
    - W 跨空间位置共享，零初始化（初始为恒等映射）

训练目标：L = L_cons + beta * L_preserve
    - L_cons：配对一致性约束（减小同图不同光度下对应特征的方向差异）
    - L_preserve：原始表征保持约束（限制原图特征偏离冻结表征）
"""
from __future__ import annotations

import torch
import numpy as np
import torch.nn as nn

D = 768          # 特征维度
BETA = 0.1       # 保持项权重（冻结配置）


class LinearAdapter(nn.Module):
    """线性残差适配器。

    可训练参数：无偏置矩阵 W ∈ R^{768×768}，共 589824 个参数。
    零初始化保证训练起始时为恒等映射。
    """

    def __init__(self, dim: int = D):
        super().__init__()
        # 零初始化的残差权重矩阵
        self.W = nn.Parameter(torch.zeros(dim, dim))

    def forward(self, z: torch.Tensor) -> torch.Tensor:
        # 输出修正量 Wz（注意 W 的转置约定）
        return z @ self.W.t()

    @property
    def num_params(self) -> int:
        return sum(p.numel() for p in self.parameters())


def adapter_forward(adapter: LinearAdapter, z: torch.Tensor) -> torch.Tensor:
    """残差适配：g(z) = z + Wz（注意：此处不做 L2 归一化，归一化在后续环节）。"""
    return z + adapter(z)


def l2norm(x: torch.Tensor) -> torch.Tensor:
    """L2 归一化（数值下限防除零）。"""
    return x / x.norm(dim=1, keepdim=True).clamp_min(1e-12)


def compute_loss(z_orig: torch.Tensor, z_aug: torch.Tensor,
                 z_frozen: torch.Tensor, beta: float = BETA):
    """计算双约束联合损失。

    参数：
        z_orig: 适配后的原图特征（已过残差映射，未归一化）
        z_aug: 适配后的光度变体特征
        z_frozen: 原图的冻结特征（参照，不参与梯度）

    返回：
        (loss, l_cons, l_preserve)：总损失及两项约束的值
    """
    n_orig = l2norm(z_orig)
    n_aug = l2norm(z_aug)
    n_frozen = l2norm(z_frozen.detach())

    # 一致性约束：1 - 配对特征归一化内积
    l_cons = 1.0 - (n_orig * n_aug).sum(dim=1).mean()
    # 保持约束：1 - 原图适配特征与冻结特征归一化内积
    l_preserve = 1.0 - (n_orig * n_frozen).sum(dim=1).mean()

    loss = l_cons + beta * l_preserve
    return loss, float(l_cons.item()), float(l_preserve.item())


def train_r1(adapter: LinearAdapter, train_feat, train_aug,
             val_feat, val_aug, dev: torch.device, seed: int = 0,
             lr: float = 1e-3, batch_imgs: int = 8, max_steps: int = 300,
             eval_every: int = 5, patience_steps: int = 30, beta: float = BETA):
    """训练线性残差适配器（AdamW + 早停）。

    参数：
        adapter: 待训练的 LinearAdapter
        train_feat: 训练原图冻结特征，形状 (N_train, 1024, 768)
        train_aug: 训练原图的 6 种光度变体特征，形状 (N_train, 6, 1024, 768)
        val_feat / val_aug: 验证集特征（用于一致性损失监测，不参与参数更新）
        dev: 训练设备
        seed: 随机种子
        lr: 学习率
        batch_imgs: 批大小（每步抽取的图像数）
        max_steps: 最大训练步数
        eval_every: 每多少步验证一次
        patience_steps: 早停阈值（连续无改善步数）
        beta: 保持项权重

    返回：
        训练报告 dict（含 steps_used、best_val、loss_finite 等）
    """
    torch.manual_seed(seed)
    rng = np.random.default_rng(seed)
    opt = torch.optim.AdamW(adapter.parameters(), lr=lr)

    N = train_feat.shape[0]
    K = train_aug.shape[1]  # 6
    best_val = float("inf")
    no_improve = 0
    report = {"steps_used": 0, "best_val": float("nan"), "loss_finite": True}

    report["history"] = []
    for step in range(max_steps):
        # 有放回抽取 batch_imgs 张训练图，每张随机选一种光度变体
        idx = rng.integers(0, N, size=batch_imgs)
        aidx = rng.integers(0, K, size=batch_imgs)

        z = torch.from_numpy(train_feat[idx].reshape(-1, D)).to(dev)
        za = torch.from_numpy(train_aug[idx, aidx].reshape(-1, D)).to(dev)

        opt.zero_grad()
        z_orig = adapter_forward(adapter, z)
        z_aug = adapter_forward(adapter, za)
        loss, cons, preserve = compute_loss(z_orig, z_aug, z, beta)

        if not torch.isfinite(loss):
            report["loss_finite"] = False
            break
        loss.backward()
        opt.step()
        report["steps_used"] = step + 1
        row = dict(step=step+1, loss=loss.item(), consistency=cons, preserve=preserve, validation=None)
        report["history"].append(row)

        # 验证：每 eval_every 步在验证集上评估一致性损失
        if (step + 1) % eval_every == 0:
            v = _val_consistency_loss(adapter, val_feat, val_aug, dev)
            row["validation"] = v
            if v < best_val - 1e-6:
                best_val = v
                no_improve = 0
            else:
                no_improve += 1
            if no_improve * eval_every >= patience_steps:
                break


    report["best_val"] = best_val if best_val < float("inf") else float("nan")
    return report


def _val_consistency_loss(adapter, val_feat, val_aug, dev):
    """验证集一致性损失：每张验证图与其 6 种光度变体配对的一致性损失均值。"""
    N = val_feat.shape[0]
    K = val_aug.shape[1]
    acc, cnt = 0.0, 0
    with torch.inference_mode():
        for i in range(N):
            z = torch.from_numpy(val_feat[i].reshape(-1, D)).to(dev)
            z_orig = adapter_forward(adapter, z)
            for k in range(K):
                za = torch.from_numpy(val_aug[i, k].reshape(-1, D)).to(dev)
                z_aug = adapter_forward(adapter, za)
                acc += float((1.0 - (l2norm(z_orig) * l2norm(z_aug)).sum(dim=1)).mean().item())
                cnt += 1
    return acc / max(1, cnt)
