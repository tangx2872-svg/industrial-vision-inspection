# -*- coding: utf-8 -*-
"""工业图像异常检测与智能复核系统 V4.0 —— 后端服务。

基于 Starlette 的本地 HTTP 服务（127.0.0.1:8796），单推理队列，
SQLite 持久化。所有检测结果来自真实模型推理；实验展示数据只读复用原实验。

接口：
    GET  /api/health
    GET  /api/model
    POST /api/batches
    GET  /api/batches
    GET  /api/batches/{id}
    DELETE /api/batches/{id}
    POST /api/batches/{id}/images
    POST /api/batches/{id}/run
    POST /api/batches/{id}/cancel
    GET  /api/items/{id}
    POST /api/items/{id}/review
    POST /api/items/{id}/retry
    GET  /api/items/{id}/image
    GET  /api/items/{id}/overlay
    GET  /api/items/{id}/grid
    GET  /api/batches/{id}/export
"""
from __future__ import annotations

import hashlib
import io
import json
import queue
import threading
import time
import traceback
from pathlib import Path

import numpy as np
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import (
    FileResponse,
    JSONResponse,
    PlainTextResponse,
    Response,
)
from starlette.routing import Route
from starlette.staticfiles import StaticFiles

from . import config, db, export, experiment, heatmap
from .inference import InferenceError, get_service

MAX_IMAGES = config.CONFIG["storage"]["max_images_per_batch"]
MAX_IMAGE_BYTES = config.CONFIG["inference"]["max_image_bytes"]

app = None  # 在 routes 定义后初始化


# ---------------------------------------------------------------------------
# 单推理队列（后台线程串行处理）
# ---------------------------------------------------------------------------
class _InferenceQueue:
    """串行推理队列：一次只推理一张图。"""

    def __init__(self):
        self._q: queue.Queue = queue.Queue()
        self._stop = threading.Event()
        self._worker = threading.Thread(target=self._run, daemon=True)
        self._worker.start()
        self.current_item_id: str | None = None

    def submit(self, item_id: str) -> None:
        self._q.put(item_id)

    def _run(self):
        svc = get_service()
        while not self._stop.is_set():
            try:
                item_id = self._q.get(timeout=0.5)
            except queue.Empty:
                continue
            self.current_item_id = item_id
            self._process(svc, item_id)
            self.current_item_id = None

    def _process(self, svc, item_id: str):
        item = db.get_item(item_id)
        if item is None:
            return
        if item["status"] in ("cancelled",):
            return
        db.set_item_status(item_id, "running")
        try:
            raw = Path(item["image_path"]).read_bytes()
            result = svc.infer(raw)
        except InferenceError as exc:
            db.set_item_status(item_id, "failed", str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            db.set_item_status(item_id, "failed", f"推理失败：{exc}")
            return

        # 保存网格与叠加图
        try:
            grids = result["models"]
            f0_grid = np.asarray(grids["F0"]["grid"], dtype="float32")
            iclra_grid = np.asarray(grids["ICLRA"]["grid"], dtype="float32")

            item_dir = config.DATA_DIR / "grids"
            item_dir.mkdir(parents=True, exist_ok=True)
            grid_path = item_dir / f"{item_id}.npz"
            np.savez(grid_path, F0=f0_grid, ICLRA=iclra_grid)

            # 叠加图（F0 与 ICLRA 共用 0~max 色标），文件名按 item_id 命名
            overlay_dir = config.DATA_DIR / "overlays"
            overlay_dir.mkdir(parents=True, exist_ok=True)
            # 用 item_id 命名的原图副本作为 heatmap 的 stem 来源
            id_img = config.DATA_DIR / "images" / f"{item_id}.png"
            if not id_img.exists():
                import shutil
                shutil.copyfile(item["image_path"], str(id_img))
            heatmap.save_overlays(
                str(id_img),
                {"F0": f0_grid, "ICLRA": iclra_grid},
                str(overlay_dir),
            )
            overlay_iclra = overlay_dir / f"{item_id}_ICLRA.png"
            overlay_f0 = overlay_dir / f"{item_id}_F0.png"

            search_ms = max(grids["F0"]["search_ms"], grids["ICLRA"]["search_ms"])
            db.set_item_result(
                item_id,
                f0_score=grids["F0"]["score"],
                iclra_score=grids["ICLRA"]["score"],
                feature_ms=result["feature_ms"],
                search_ms=search_ms,
                total_ms=result["total_ms"],
                grid_path=str(grid_path),
                overlay_path=str(overlay_iclra),
                model_version=svc._version,
            )
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            db.set_item_status(item_id, "failed", f"结果保存失败：{exc}")
        finally:
            # 更新批次状态：若该批次已无排队/运行项，标记为 completed
            _maybe_complete_batch(item["batch_id"])


def _maybe_complete_batch(bid: str) -> None:
    items = db.list_items(bid)
    if not items:
        return
    if any(it["status"] in ("queued", "running") for it in items):
        return
    db.update_batch_status(bid, "completed")


_inf_queue = _InferenceQueue()


# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------
def _json(data, status=200):
    return JSONResponse(data, status_code=status)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _batch_summary(bid: str) -> dict:
    batch = db.get_batch(bid)
    if batch is None:
        return {}
    items = db.list_items(bid)
    by_status = db.count_items_by_status(bid)
    by_review = db.count_items_by_review(bid)
    # 按 ICLRA 得分降序（仅成功项参与排序）
    scored = [it for it in items if it["status"] == "done"]
    scored.sort(key=lambda x: (x["iclra_score"] if x["iclra_score"] is not None else -1), reverse=True)
    return {
        **batch,
        "items": items,
        "count": len(items),
        "by_status": by_status,
        "by_review": by_review,
        "order_ids": [it["id"] for it in scored],
    }


def _item_full(iid: str) -> dict:
    item = db.get_item(iid)
    if item is None:
        return {}
    out = dict(item)
    # 附加热力图网格（用于前端渲染）
    if item.get("grid_path") and Path(item["grid_path"]).exists():
        try:
            data = np.load(item["grid_path"])
            out["grids"] = {k: data[k].tolist() for k in data.files}
            # 附加热力图元数据：共同色标范围与两模型峰值（内部零基索引）
            f0 = data["F0"] if "F0" in data.files else None
            ic = data["ICLRA"] if "ICLRA" in data.files else None
            vmax = 0.0
            peak_f0 = peak_iclra = None
            if f0 is not None:
                vmax = max(vmax, float(f0.max()))
                peak_f0 = list(divmod(int(np.argmax(f0)), heatmap.GRID_SIZE))
            if ic is not None:
                vmax = max(vmax, float(ic.max()))
                peak_iclra = list(divmod(int(np.argmax(ic)), heatmap.GRID_SIZE))
            out["overlay_meta"] = {
                "vmin": 0.0,
                "vmax": vmax,
                "peak_f0": peak_f0,
                "peak_iclra": peak_iclra,
                "grid_size": heatmap.GRID_SIZE,
                "cell": heatmap.CELL,
            }
        except Exception:  # noqa: BLE001
            out["grids"] = None
            out["overlay_meta"] = None
    else:
        out["grids"] = None
        out["overlay_meta"] = None
    return out


# ---------------------------------------------------------------------------
# 路由
# ---------------------------------------------------------------------------
async def health(request: Request):
    svc = get_service()
    return _json({"status": "ok", "app": config.CONFIG["app"]["name"],
                  "version": config.CONFIG["app"]["version"]})


async def model_status(request: Request):
    svc = get_service()
    st = svc.status()
    product = config.CONFIG["active_product"]
    return _json({
        "model": st,
        "product": product,
        "calibrated": product.get("calibrated", False),
    })


async def create_batch(request: Request):
    body = await request.json()
    batch_no = (body.get("batch_no") or "").strip()
    if not batch_no:
        return _json({"error": "批次号不能为空"}, 400)
    product = config.CONFIG["active_product"]
    is_sample = bool(body.get("is_sample", False))
    batch = db.create_batch(
        batch_no=batch_no,
        product_id=product["product_id"],
        product_name=product["product_name"],
        view=product["view"],
        beta=product["beta"],
        model_version=config.CONFIG["app"]["version"],
        is_sample=is_sample,
    )
    return _json(batch)


async def list_batches(request: Request):
    batches = db.list_batches()
    return _json({"batches": batches})


async def get_batch(request: Request):
    bid = request.path_params["id"]
    summary = _batch_summary(bid)
    if not summary:
        return _json({"error": "批次不存在"}, 404)
    return _json(summary)


async def delete_batch(request: Request):
    bid = request.path_params["id"]
    deleted = db.delete_batch(bid)
    if deleted is None:
        return _json({"error": "批次不存在"}, 404)
    return _json({"deleted": deleted["id"]})


async def add_images(request: Request):
    bid = request.path_params["id"]
    batch = db.get_batch(bid)
    if batch is None:
        return _json({"error": "批次不存在"}, 404)

    form = await request.form()
    files = form.getlist("files")
    work_nos = form.getlist("work_nos")  # 可选：与文件一一对应的工件号
    if not files:
        return _json({"error": "未选择文件"}, 400)

    existing = db.list_items(bid)
    if len(existing) + len(files) > MAX_IMAGES:
        return _json({"error": f"每批最多 {MAX_IMAGES} 张图片"}, 400)

    model_version = config.CONFIG["app"]["version"]
    added = []
    errors = []
    for i, f in enumerate(files):
        raw = f.file.read() if hasattr(f, "file") else await f.read()
        if len(raw) > MAX_IMAGE_BYTES:
            errors.append({"filename": f.filename, "error": "图片超过 10 MB"})
            continue
        work_no = work_nos[i].strip() if i < len(work_nos) and work_nos[i].strip() else None
        sha = _sha256(raw)
        # 内部唯一 ID 存文件
        ext = Path(f.filename or "image.png").suffix.lower() or ".png"
        if ext not in (".png", ".jpg", ".jpeg", ".webp"):
            ext = ".png"
        save_path = config.DATA_DIR / "images" / f"{_uid_hex()}{ext}"
        save_path.write_bytes(raw)
        item = db.add_item(bid, work_no, f.filename, sha, str(save_path), model_version)
        added.append(item)
    db.update_batch_status(bid, "created")
    return _json({"added": added, "errors": errors,
                  "count": len(added)})


def _uid_hex() -> str:
    import uuid
    return uuid.uuid4().hex


async def run_batch(request: Request):
    bid = request.path_params["id"]
    batch = db.get_batch(bid)
    if batch is None:
        return _json({"error": "批次不存在"}, 404)
    items = db.list_items(bid)
    queued = [it for it in items if it["status"] in ("queued", "failed")]
    if not queued:
        return _json({"error": "没有可检测的图片"}, 400)
    for it in queued:
        if it["status"] != "running":
            db.set_item_status(it["id"], "queued")
            _inf_queue.submit(it["id"])
    db.update_batch_status(bid, "running")
    return _json({"queued": len(queued)})


async def cancel_batch(request: Request):
    bid = request.path_params["id"]
    items = db.list_items(bid)
    cancelled = 0
    for it in items:
        if it["status"] in ("queued",):
            db.set_item_status(it["id"], "cancelled")
            cancelled += 1
    return _json({"cancelled": cancelled})


async def get_item(request: Request):
    iid = request.path_params["id"]
    item = _item_full(iid)
    if not item:
        return _json({"error": "记录不存在"}, 404)
    return _json(item)


async def review_item(request: Request):
    iid = request.path_params["id"]
    body = await request.json()
    review_status = body.get("review_status")
    if review_status not in ("normal", "abnormal", "reshoot", "pending"):
        return _json({"error": "无效的复核状态"}, 400)
    note = body.get("note")
    db.set_item_review(iid, review_status, note)
    return _json(_item_full(iid))


async def retry_item(request: Request):
    iid = request.path_params["id"]
    item = db.get_item(iid)
    if item is None:
        return _json({"error": "记录不存在"}, 404)
    if item["status"] not in ("failed", "cancelled", "queued"):
        db.set_item_status(iid, "queued")
    _inf_queue.submit(iid)
    return _json({"queued": True})


async def item_image(request: Request):
    iid = request.path_params["id"]
    item = db.get_item(iid)
    if item is None or not item.get("image_path"):
        return _json({"error": "无图片"}, 404)
    return FileResponse(item["image_path"])


async def item_overlay(request: Request):
    iid = request.path_params["id"]
    method = request.query_params.get("method", "ICLRA")
    item = db.get_item(iid)
    if item is None:
        return _json({"error": "记录不存在"}, 404)
    overlay_path = config.DATA_DIR / "overlays" / f"{iid}_{method}.png"
    if not overlay_path.exists():
        return _json({"error": "叠加图不存在"}, 404)
    return FileResponse(str(overlay_path))


async def item_grid(request: Request):
    iid = request.path_params["id"]
    item = db.get_item(iid)
    if item is None or not item.get("grid_path"):
        return _json({"error": "无网格数据"}, 404)
    data = np.load(item["grid_path"])
    return _json({k: data[k].tolist() for k in data.files})


async def sample_image(request: Request):
    """从原工程只读读取示例图片（samples/test）。"""
    name = request.path_params["name"]
    if not name or "/" in name or "\\" in name or ".." in name:
        return _json({"error": "非法文件名"}, 400)
    p = config.MODEL_ROOT / "samples" / "test" / name
    if not p.is_file():
        return _json({"error": "示例不存在"}, 404)
    return FileResponse(str(p))


async def export_batch(request: Request):
    bid = request.path_params["id"]
    fmt = request.query_params.get("format", "csv")
    batch = db.get_batch(bid)
    if batch is None:
        return _json({"error": "批次不存在"}, 404)
    if fmt == "csv":
        data = export.build_csv(bid)
        name = f"{batch['batch_no']}_检测记录.csv"
        return Response(data, media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{_quote(name)}"})
    if fmt == "json":
        data = export.build_json(bid)
        name = f"{batch['batch_no']}_原始数据.json"
        return Response(data, media_type="application/json",
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{_quote(name)}"})
    return _json({"error": "不支持的导出格式"}, 400)


def _quote(s: str) -> str:
    from urllib.parse import quote
    return quote(s)


# ---------------------------------------------------------------------------
# 实验展示接口（只读复用原实验数据）
# ---------------------------------------------------------------------------
async def exp_principle(request: Request):
    return _json(experiment.model_principle())


async def exp_training(request: Request):
    return _json(experiment.training_process())


async def exp_test(request: Request):
    return _json(experiment.test_performance())


async def exp_split(request: Request):
    return _json(experiment.dataset_split())


async def exp_selection(request: Request):
    return _json(experiment.validation_selection())


async def exp_histories(request: Request):
    return _json(experiment.selection_histories())


async def exp_ablation(request: Request):
    return _json(experiment.ablation())


async def exp_archive(request: Request):
    return _json(experiment.archive_results())


async def exp_samples(request: Request):
    return _json(experiment.sample_scores())


# ---------------------------------------------------------------------------
# 路由注册
# ---------------------------------------------------------------------------
routes = [
    Route("/api/health", health, methods=["GET"]),
    Route("/api/model", model_status, methods=["GET"]),
    Route("/api/batches", create_batch, methods=["POST"]),
    Route("/api/batches", list_batches, methods=["GET"]),
    Route("/api/batches/{id}", get_batch, methods=["GET"]),
    Route("/api/batches/{id}", delete_batch, methods=["DELETE"]),
    Route("/api/batches/{id}/images", add_images, methods=["POST"]),
    Route("/api/batches/{id}/run", run_batch, methods=["POST"]),
    Route("/api/batches/{id}/cancel", cancel_batch, methods=["POST"]),
    Route("/api/items/{id}", get_item, methods=["GET"]),
    Route("/api/items/{id}/review", review_item, methods=["POST"]),
    Route("/api/items/{id}/retry", retry_item, methods=["POST"]),
    Route("/api/items/{id}/image", item_image, methods=["GET"]),
    Route("/api/items/{id}/overlay", item_overlay, methods=["GET"]),
    Route("/api/items/{id}/grid", item_grid, methods=["GET"]),
    Route("/api/batches/{id}/export", export_batch, methods=["GET"]),
    Route("/api/samples/{name}", sample_image, methods=["GET"]),
    Route("/api/experiment/principle", exp_principle, methods=["GET"]),
    Route("/api/experiment/training", exp_training, methods=["GET"]),
    Route("/api/experiment/test", exp_test, methods=["GET"]),
    Route("/api/experiment/split", exp_split, methods=["GET"]),
    Route("/api/experiment/selection", exp_selection, methods=["GET"]),
    Route("/api/experiment/histories", exp_histories, methods=["GET"]),
    Route("/api/experiment/ablation", exp_ablation, methods=["GET"]),
    Route("/api/experiment/archive", exp_archive, methods=["GET"]),
    Route("/api/experiment/samples", exp_samples, methods=["GET"]),
]

# 静态文件（前端）
frontend_dir = config.ROOT / "frontend"


async def index(request: Request):
    return FileResponse(str(frontend_dir / "index.html"))


routes.insert(0, Route("/", index, methods=["GET"]))

app = Starlette(routes=routes)
app.mount("/static", StaticFiles(directory=str(frontend_dir)), name="static")

# 初始化数据库（幂等），确保 uvicorn 直接加载 app 时表已就绪
db.init_db()


def create_app() -> Starlette:
    db.init_db()
    return app


if __name__ == "__main__":
    import uvicorn
    db.init_db()
    cfg = config.CONFIG
    print(f"启动 {cfg['app']['name']} V{cfg['app']['version']}")
    print(f"访问 http://{cfg['app']['host']}:{cfg['app']['port']}")
    uvicorn.run(app, host=cfg["app"]["host"], port=cfg["app"]["port"], log_level="info")
