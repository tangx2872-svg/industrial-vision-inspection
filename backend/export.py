# -*- coding: utf-8 -*-
"""结果导出：UTF-8 BOM CSV、单图叠加 PNG、原始 JSON。

CSV 防止公式注入（以 = + - @ 开头的单元格加前导单引号）。
"""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path

from . import db


def _safe_csv(value) -> str:
    """防止 CSV 公式注入。"""
    if value is None:
        return ""
    s = str(value)
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        s = "'" + s
    return s


def build_csv(bid: str) -> bytes:
    """生成批次 CSV（UTF-8 BOM）。"""
    batch = db.get_batch(bid)
    items = db.list_items(bid)
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n")
    header = [
        "批次号", "工件号", "文件名", "模型版本", "F0得分", "ICLRA得分",
        "特征耗时(ms)", "检索耗时(ms)", "总耗时(ms)", "人工结论", "备注",
        "检测时间", "复核时间",
    ]
    writer.writerow(header)
    status_map = {"normal": "正常", "abnormal": "异常", "pending": "待复核", "reshoot": "待复拍"}
    for it in items:
        search_ms = (it.get("search_ms") or 0)
        writer.writerow([
            _safe_csv(batch["batch_no"]),
            _safe_csv(it.get("work_no") or ""),
            _safe_csv(it.get("filename") or ""),
            _safe_csv(it.get("model_version") or ""),
            _safe_csv(f"{it['f0_score']:.5f}" if it.get("f0_score") is not None else ""),
            _safe_csv(f"{it['iclra_score']:.5f}" if it.get("iclra_score") is not None else ""),
            _safe_csv(f"{it.get('feature_ms') or 0:.2f}"),
            _safe_csv(f"{search_ms:.2f}"),
            _safe_csv(f"{it.get('total_ms') or 0:.2f}"),
            _safe_csv(status_map.get(it.get("review_status"), it.get("review_status") or "")),
            _safe_csv(it.get("review_note") or ""),
            _safe_csv(it.get("created_at") or ""),
            _safe_csv(it.get("reviewed_at") or ""),
        ])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def build_json(bid: str) -> bytes:
    """生成批次原始 JSON（含 32x32 网格）。"""
    batch = db.get_batch(bid)
    items = db.list_items(bid)
    out = {
        "batch": {
            "batch_no": batch["batch_no"],
            "product_id": batch["product_id"],
            "product_name": batch["product_name"],
            "view": batch["view"],
            "beta": batch["beta"],
            "model_version": batch["model_version"],
            "created_at": batch["created_at"],
        },
        "items": [],
    }
    for it in items:
        grids = {}
        for method, path_key in (("F0", "grid_path"), ("ICLRA", "grid_path")):
            pass
        # 网格路径以 npz 保存，此处读取 F0/ICLRA 原始网格
        entry = {
            "id": it["id"],
            "work_no": it.get("work_no"),
            "filename": it.get("filename"),
            "status": it.get("status"),
            "review_status": it.get("review_status"),
            "review_note": it.get("review_note"),
            "f0_score": it.get("f0_score"),
            "iclra_score": it.get("iclra_score"),
            "feature_ms": it.get("feature_ms"),
            "search_ms": it.get("search_ms"),
            "total_ms": it.get("total_ms"),
            "error": it.get("error"),
            "created_at": it.get("created_at"),
            "reviewed_at": it.get("reviewed_at"),
        }
        grids_path = it.get("grid_path")
        if grids_path and Path(grids_path).exists():
            import numpy as np
            data = np.load(grids_path)
            entry["grids"] = {k: data[k].tolist() for k in data.files}
        out["items"].append(entry)
    return json.dumps(out, ensure_ascii=False, indent=2).encode("utf-8")
