# -*- coding: utf-8 -*-
"""机器学习实验数据读取与聚合（课程展示用）。

从原工程只读加载实验产物，不修改原始科研实验：
- 03_演示系统/ICLRA 下：demo/history.csv（主实验训练损失/早停）、
  demo/training.json（训练配置）、demo/metrics.json（测试集指标）、
  demo/scores.csv（10 张示例得分）、beta.csv（消融实验）、
  archive.csv.gz（十类归档结果）、manifest.csv（样本划分）
- 07_验证集选优补充实验/selection 下：decision.json（β 选优决策）、
  history_*.csv（各 β 训练历史）、validation.csv、test.csv、split.csv、metrics.json

AUROC/AP 复算与 evaluate.py / src.metrics 一致（同分整组处理、AP 不插值），
确保展示的归档/选优指标为真实实验数据，不冒充实时推理。
"""
from __future__ import annotations

import csv
import gzip
import json
from itertools import groupby
from pathlib import Path

from . import config

# 主实验历史
_MAIN_HISTORY = config.MODEL_ROOT / "demo" / "history.csv"
_MAIN_TRAINING = config.MODEL_ROOT / "demo" / "training.json"
_MAIN_METRICS = config.MODEL_ROOT / "demo" / "metrics.json"
_MAIN_SCORES = config.MODEL_ROOT / "demo" / "scores.csv"
_MANIFEST = config.MODEL_ROOT / "manifest.csv"
_BETA_CSV = config.MODEL_ROOT / "beta.csv"
_ARCHIVE = config.MODEL_ROOT / "archive.csv.gz"

# 验证集选优
_SELECTION = config.EXPERIMENT_ROOT
_DECISION = _SELECTION / "decision.json" if _SELECTION else None
_SEL_METRICS = _SELECTION / "metrics.json" if _SELECTION else None
_VALIDATION = _SELECTION / "validation.csv" if _SELECTION else None
_TEST = _SELECTION / "test.csv" if _SELECTION else None
_SPLIT = _SELECTION / "split.csv" if _SELECTION else None


def _metrics(labels, scores):
    """图像级排序指标（AUROC / AP），与 src/metrics.py 一致。"""
    pairs = sorted(zip(scores, labels), reverse=True)
    pos = sum(y for _, y in pairs)
    neg = len(pairs) - pos
    if not pos or not neg:
        return {"AUROC": None, "AP": None}
    tp = fp = auc = ap = 0
    for _, group in groupby(pairs, key=lambda p: p[0]):
        ys = [y for _, y in group]
        p = sum(ys)
        n = len(ys) - p
        auc += (tp + p / 2) * n
        tp += p
        fp += n
        ap += p * tp / (tp + fp)
    return {"AUROC": round(auc / (pos * neg), 6), "AP": round(ap / pos, 6)}


def _read_csv(path: Path, encoding="utf-8-sig"):
    if not path.exists():
        return []
    with path.open(encoding=encoding, newline="") as f:
        return list(csv.DictReader(f))


def _read_json(path: Path):
    if not path or not path.exists():
        return None
    with path.open(encoding="utf-8") as f:
        return json.load(f)


# ---------------------------------------------------------------------------
# 模型原理（静态说明 + 真实配置）
# ---------------------------------------------------------------------------
def model_principle() -> dict:
    training = _read_json(_MAIN_TRAINING) or {}
    return {
        "backbone": "DINOv2 ViT-B/14（冻结，不做梯度更新）",
        "method": "光照一致性线性残差适配（ICLRA）",
        "adapter": "线性残差适配器 A，作用于冻结主干特征上",
        "baseline": "F0：冻结主干零适配的近邻异常基线",
        "scoring": "32×32 近邻距离网格，分数取网格最大值",
        "beta": training.get("beta", 0.10),
        "train": training.get("train", 8),
        "val": training.get("val", 2),
        "max_steps": training.get("max_steps", 300),
        "seed": training.get("seed", 0),
        "device": training.get("device", "cuda"),
    }


# ---------------------------------------------------------------------------
# 训练过程：损失曲线 + 早停
# ---------------------------------------------------------------------------
def training_process() -> dict:
    rows = _read_csv(_MAIN_HISTORY)
    training = _read_json(_MAIN_TRAINING) or {}
    steps = []
    loss = []
    val = []
    for r in rows:
        steps.append(int(r.get("step", 0)))
        loss.append(float(r.get("loss", 0)))
        v = r.get("validation")
        val.append(float(v) if v not in (None, "") else None)
    return {
        "steps": steps,
        "loss": loss,
        "validation": val,
        "steps_used": training.get("steps_used", len(steps)),
        "best_val": training.get("best_val"),
        "loss_finite": training.get("loss_finite", True),
        "max_steps": training.get("max_steps", 300),
        "beta": training.get("beta", 0.10),
        "train": training.get("train", 8),
        "val": training.get("val", 2),
        "early_stop_note": (
            "训练按验证损失早停：在 validation 列达到最低点后，"
            "若后续若干步不再改善即停止，避免过拟合；"
            f"最终采用第 {training.get('steps_used', '—')} 步的权重。"
        ),
    }


# ---------------------------------------------------------------------------
# 测试集性能评估（按来源区分，避免指标混用）
# ---------------------------------------------------------------------------
def test_performance() -> dict:
    """返回两类独立的测试评估，不混用：
    - heldout（284 张留出测试集）：来自 07 验证集选优补充实验 selection/metrics.json，
      固定 β=0.50 后一次评估（未部署，仅作验收对照）。
    - demo（10 张演示留出图）：来自主实验 demo/metrics.json，
      对应在线演示模型 β=0.10，规模小，仅用于直观展示。
    """
    sel = _read_json(_SEL_METRICS) or {}
    demo = _read_json(_MAIN_METRICS) or {}
    return {
        "heldout": {
            "count": 284,
            "F0": {"AUROC": sel.get("F0", {}).get("AUROC"),
                   "AP": sel.get("F0", {}).get("AP")},
            "ICLRA_best": sel.get("0.50", {}),
            "best_beta": "0.50",
            "note": "Bird 留出测试集（284 张）在固定 β=0.50 配置下的一次性评估，"
                    "该配置未部署，仅作验收对照。",
        },
        "demo": {
            "count": 10,
            "beta": "0.10",
            "F0": {"AUROC": demo.get("F0", {}).get("AUROC"),
                   "AP": demo.get("F0", {}).get("AP")},
            "ICLRA": {"AUROC": demo.get("ICLRA", {}).get("AUROC"),
                      "AP": demo.get("ICLRA", {}).get("AP")},
            "note": "在线演示模型 β=0.10 在 10 张演示留出图上的指标，"
                    "样本极少，不代表产线准确率。",
        },
    }


# ---------------------------------------------------------------------------
# 样本划分（区分来源，不再用 split.csv 覆盖 manifest.csv）
# ---------------------------------------------------------------------------
def dataset_split() -> dict:
    """返回 Bird 数据集完整划分，按来源分区，不把缺失字段填 0：
    - 训练集（8 张）与早停监测（2 张）：来自主实验 manifest.csv；
    - 带标签验证集（273 张）与留出测试集（284 张）：来自选优实验 split.csv。
    """
    manifest = _read_csv(_MANIFEST, encoding="utf-8")
    train_files = [r.get("file", "") for r in manifest if r.get("split") == "train"]
    val_files = [r.get("file", "") for r in manifest if r.get("split") == "val"]
    # 主实验 demo 的测试（10 张演示留出图）
    demo_test_files = [r.get("file", "") for r in manifest if r.get("split") == "test"]

    sel_split = _read_csv(_SPLIT) if _SPLIT else []
    val_sel = [r for r in sel_split if r.get("split") == "validation"]
    test_sel = [r for r in sel_split if r.get("split") == "test"]

    return {
        "train": {
            "count": len(train_files),
            "label": "训练集（正常件）",
            "source": "主实验 manifest.csv",
            "files": train_files,
        },
        "early_stop": {
            "count": len(val_files),
            "label": "早停监测集",
            "source": "主实验 manifest.csv",
            "files": val_files,
        },
        "validation": {
            "count": len(val_sel),
            "label": "带标签验证集",
            "source": "选优实验 selection/split.csv",
            "objects": sorted({r.get("object", "") for r in val_sel}),
        },
        "test": {
            "count": len(test_sel),
            "label": "留出测试集",
            "source": "选优实验 selection/split.csv",
            "objects": sorted({r.get("object", "") for r in test_sel}),
        },
        "demo_test": {
            "count": len(demo_test_files),
            "label": "演示留出图（β=0.10 在线演示模型）",
            "source": "主实验 manifest.csv",
            "files": demo_test_files,
        },
        "note": "Bird 数据集按工件对象划分：训练 8 张正常件、早停监测 2 张（来自主实验演示训练记录）；"
                "带标签验证 273 张、留出测试 284 张（来自选优实验 split.csv）。"
                "验证集用于 β 选优与早停，测试集仅最终评估一次；"
                "另有 10 张演示留出图专供在线演示模型（β=0.10）展示。",
    }


# ---------------------------------------------------------------------------
# 验证集选优（β 决策 + 各 β 指标 + 训练步数）
# ---------------------------------------------------------------------------
def validation_selection() -> dict:
    decision = _read_json(_DECISION) or {}
    metrics = _read_json(_SEL_METRICS) or {}
    val = decision.get("validation", {})
    steps = decision.get("steps", {})
    betas = sorted(val.keys(), key=lambda x: float(x))
    return {
        "best": decision.get("best"),
        "betas": betas,
        "auroc": [round(val[b]["AUROC"], 4) for b in betas],
        "ap": [round(val[b]["AP"], 4) for b in betas],
        "steps": [steps.get(b) for b in betas],
        "validation": {b: {"AUROC": round(val[b]["AUROC"], 6), "AP": round(val[b]["AP"], 6)}
                       for b in betas},
        "test_metrics": {
            "F0": metrics.get("F0"),
            "0.50": metrics.get("0.50"),
        },
        "note": "带标签验证集选优：比较 β ∈ {0.00,0.05,0.10,0.20,0.50} 的验证 AUROC/AP，"
                "选最优 β 用于留出测试集。注意：Bird 单独选优 β=0.50 未部署，"
                "实时演示沿用主实验 β=0.10。",
    }


# ---------------------------------------------------------------------------
# 各 β 训练历史（用于选优页损失曲线）
# ---------------------------------------------------------------------------
def selection_histories() -> dict:
    out = {}
    if not _SELECTION:
        return out
    for beta in ("0.00", "0.05", "0.10", "0.20", "0.50"):
        p = _SELECTION / f"history_{beta}.csv"
        rows = _read_csv(p)
        steps, loss = [], []
        for r in rows:
            steps.append(int(r.get("step", 0)))
            loss.append(float(r.get("loss", 0)))
        out[beta] = {"steps": steps, "loss": loss}
    return out


# ---------------------------------------------------------------------------
# 消融实验（beta.csv：不同 β 的 robustness / 早停步数 / d-prime）
# ---------------------------------------------------------------------------
def ablation() -> dict:
    rows = _read_csv(_BETA_CSV, encoding="utf-8")
    bird = [r for r in rows if r.get("category") == "Bird"]
    bird_sorted = sorted(bird, key=lambda x: float(x.get("beta", 0)))
    data = []
    for r in bird_sorted:
        data.append({
            "beta": float(r.get("beta", 0)),
            "AUROC": float(r.get("AUROC", 0)),
            "AP": float(r.get("AP", 0)),
            "d_prime": float(r.get("d_prime", 0)),
            "robustness_score": float(r.get("robustness_score", 0)),
            "illum_shift": float(r.get("illum_shift", 0)),
            "steps_used": int(float(r.get("steps_used", 0))),
            "std_ratio": float(r.get("std_ratio", 0)),
            "collapsed": (r.get("collapsed", "False") == "True"),
        })
    return {
        "data": data,
        "note": "β 控制残差适配的强度：β=0 退化为 F0 基线；β 越大适配越强。"
                "消融表明适度 β（0.1~0.5）在鲁棒性（光照偏移下）与判别力间取得平衡，"
                "过大 β 可能使特征趋于塌缩（collapsed）。",
    }


# ---------------------------------------------------------------------------
# 十类归档性能（archive.csv.gz 复算，与 evaluate.py replay 一致）
# ---------------------------------------------------------------------------
def archive_results() -> dict:
    """归档结果复算（与 evaluate.py replay 一致）。

    按 (dataset, category, split, seed) 分组先逐组计算，再等权平均。
    提供三层口径：
    - categories：12 个类别的逐类结果（F0/ICLRA AUROC、dAUROC、样本数、分组）
    - macro_avg：M²AD 十类归档宏平均（M2AD-10，来自 e22 全部类别）
    - dev / heldout：开发集（Bird/Car/Cube）与留出七类的宏平均
    """
    groups = {}
    with gzip.open(_ARCHIVE, "rt", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            key = (r["dataset"], r["category"], r["split"], r["seed"])
            groups.setdefault(key, []).append(r)

    cells = {}
    for key, rows in groups.items():
        f0 = _metrics([int(x["label"]) for x in rows],
                      [float(x["F0"]) for x in rows])
        iclra = _metrics([int(x["label"]) for x in rows],
                         [float(x["ICLRA"]) for x in rows])
        cells[key] = (f0, iclra)

    dev = {"Bird", "Car", "Cube"}
    m2ad_cats = ["Bird", "Car", "Cube", "Dice", "Doll", "Holder",
                 "Motor", "Ring", "Teapot", "Tube"]  # e22 十类
    robustad_cats = ["MetalParts", "PCB"]  # e25 两类

    # 逐类汇总（按 dataset 区分：e22 为 M²AD，e25 为 RobustAD）
    per_cat = {}
    for (dataset, cat, split, seed), (f0, iclra) in cells.items():
        grp = "开发集" if cat in dev else ("留出集" if cat in m2ad_cats else "RobustAD")
        per_cat.setdefault(cat, {"F0_AUROC": [], "ICLRA_AUROC": [],
                                 "F0_AP": [], "ICLRA_AP": [], "samples": 0,
                                 "group": grp})
        per_cat[cat]["F0_AUROC"].append(f0["AUROC"])
        per_cat[cat]["ICLRA_AUROC"].append(iclra["AUROC"])
        per_cat[cat]["F0_AP"].append(f0["AP"])
        per_cat[cat]["ICLRA_AP"].append(iclra["AP"])
        per_cat[cat]["samples"] += sum(len(rows) for rows in groups[(dataset, cat, split, seed)])

    def _mean(vals):
        vals = [v for v in vals if v is not None]
        return round(sum(vals) / len(vals), 6) if vals else None

    ordered = m2ad_cats + robustad_cats
    categories = []
    for c in ordered:
        if c not in per_cat:
            continue
        d = per_cat[c]
        f0_auc = _mean(d["F0_AUROC"])
        ic_auc = _mean(d["ICLRA_AUROC"])
        categories.append({
            "category": c,
            "group": d["group"],
            "F0": {"AUROC": f0_auc, "AP": _mean(d["F0_AP"])},
            "ICLRA": {"AUROC": ic_auc, "AP": _mean(d["ICLRA_AP"])},
            "dAUROC": round((ic_auc or 0) - (f0_auc or 0), 4),
            "samples": d["samples"],
        })

    def _macro(cats_subset):
        f0_auc = _mean([v for c in cats_subset for v in (per_cat[c]["F0_AUROC"] if c in per_cat else [])])
        ic_auc = _mean([v for c in cats_subset for v in (per_cat[c]["ICLRA_AUROC"] if c in per_cat else [])])
        f0_ap = _mean([v for c in cats_subset for v in (per_cat[c]["F0_AP"] if c in per_cat else [])])
        ic_ap = _mean([v for c in cats_subset for v in (per_cat[c]["ICLRA_AP"] if c in per_cat else [])])
        return {"F0": {"AUROC": f0_auc, "AP": f0_ap},
                "ICLRA": {"AUROC": ic_auc, "AP": ic_ap}}

    heldout_cats = [c for c in m2ad_cats if c not in dev]
    m2ad_macro = _macro(m2ad_cats)
    macro_avg = {
        "name": "M²AD 十类归档宏平均",
        "count": len(m2ad_cats),
        "F0": {"AUROC": m2ad_macro["F0"]["AUROC"], "AP": m2ad_macro["F0"]["AP"]},
        "ICLRA": {"AUROC": m2ad_macro["ICLRA"]["AUROC"], "AP": m2ad_macro["ICLRA"]["AP"]},
        "dAUROC": round((m2ad_macro["ICLRA"]["AUROC"] or 0)
                        - (m2ad_macro["F0"]["AUROC"] or 0), 4),
        "dAP": round((m2ad_macro["ICLRA"]["AP"] or 0) - (m2ad_macro["F0"]["AP"] or 0), 4),
    }

    return {
        "categories": categories,
        "macro_avg": macro_avg,
        "heldout_cats": heldout_cats,
        "note": "归档结果由 archive.csv.gz 逐图得分复算 AUROC/AP（与 evaluate.py replay 一致），"
                "每个 (dataset, category, split, seed) 组合先独立计分再等权平均。"
                "M²AD 十类（e22）归档宏平均为离线实验口径，不代表实时推理，"
                "也不代表演示模型（β=0.10）在留出测试集上的表现；"
                "MetalParts、PCB 属 RobustAD（e25），单独列出。",
    }


# ---------------------------------------------------------------------------
# 10 张示例得分（demo/scores.csv）
# ---------------------------------------------------------------------------
def sample_scores() -> dict:
    rows = _read_csv(_MAIN_SCORES, encoding="utf-8-sig")
    out = []
    for r in rows:
        out.append({
            "file": r.get("file", ""),
            "label": int(r.get("label", 0)),
            "F0": float(r.get("F0", 0)),
            "ICLRA": float(r.get("ICLRA", 0)),
        })
    return {"items": out}
