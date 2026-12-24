# -*- coding: utf-8 -*-
"""推理服务：复用原工程 ICLRA 算法（Detector / 特征提取 / 异常评分）。

本模块只读加载原工程（model_root）中的算法代码与训练权重，
封装为单例推理器。模型常驻内存，CUDA 可用时优先，否则 CPU。

推理流程（与原 app.py 的 infer() 完全一致）：
    1. EXIF 方向校正 -> RGB -> 448x448 预处理与归一化；
    2. 冻结 DINOv2 主干一次前向，共享同一组特征；
    3. 分别计算 F0 与 ICLRA 的 32x32 近邻距离网格；
    4. 分数取各自网格最大值。
"""
from __future__ import annotations

import io
import threading
import time
import traceback
from typing import Any

import numpy as np
import torch
from PIL import Image, ImageOps, UnidentifiedImageError

from . import config
from .config import MODEL_ROOT, CONFIG


class InferenceError(Exception):
    """推理相关错误（对外可读信息）。"""


class InferenceService:
    """单例推理器，模型常驻，串行推理队列（锁保护）。"""

    def __init__(self):
        self._lock = threading.Lock()
        self._detector = None
        self._device_name = None
        self._device_type = "cpu"
        self._state = "idle"  # idle / loading / ready / error
        self._last_error: str | None = None
        self._version = CONFIG["app"]["version"]

    # ---- 状态 ----
    @property
    def ready(self) -> bool:
        return self._state == "ready" and self._detector is not None

    def status(self) -> dict[str, Any]:
        return {
            "state": self._state,
            "device": self._device_name or "未初始化",
            "device_type": self._device_type,
            "last_error": self._last_error,
            "model_root": str(MODEL_ROOT),
            "version": self._version,
            "calibrated": False,
        }

    # ---- 加载 ----
    def load(self) -> None:
        """加载模型（懒加载，首次推理时调用）。"""
        if self._detector is not None:
            return
        with self._lock:
            if self._detector is not None:
                return
            self._state = "loading"
            self._last_error = None
            try:
                config.ensure_model_root()
                config.get_model_root_on_syspath()

                # 导入原工程模块（只读复用）
                from src.config import backbone as _backbone  # noqa: F401
                from predict import Detector

                device_str = CONFIG["inference"].get("device", "auto")
                if device_str == "auto":
                    device_str = "cuda" if torch.cuda.is_available() else "cpu"

                device = torch.device(device_str)
                if device.type == "cuda":
                    self._device_type = "cuda"
                    self._device_name = torch.cuda.get_device_name(0)
                else:
                    self._device_type = "cpu"
                    self._device_name = "CPU"

                # 原工程 backbone() 依据其 config 的 HUB/权重路径加载；
                # 通过环境变量显式指定权重与源码，避免依赖 torch.hub 缓存。
                import os
                model_root = MODEL_ROOT
                hub = model_root / "backbone"
                os.environ.setdefault(
                    "DINO_SRC",
                    str(hub / "facebookresearch_dinov2_main"),
                )
                os.environ.setdefault(
                    "DINO_WEIGHT",
                    str(hub / "checkpoints" / "dinov2_vitb14_pretrain.pth"),
                )

                from src.config import backbone
                model = backbone(device)
                detector = Detector(model, device, model_root / "demo")

                self._detector = detector
                self._state = "ready"
            except Exception as exc:  # noqa: BLE001
                self._state = "error"
                self._last_error = f"{type(exc).__name__}: {exc}"
                traceback.print_exc()

    # ---- 推理 ----
    def infer(self, raw: bytes) -> dict[str, Any]:
        """对单张图片执行真实模型推理。

        返回 {models:{F0:{score,grid,search_ms}, ICLRA:{...}},
              feature_ms, total_ms}
        """
        self.load()
        if not self.ready:
            raise InferenceError(self._build_fix_hint())

        # 解码校验（与原工程 infer 一致）
        try:
            with Image.open(io.BytesIO(raw), formats=["PNG", "JPEG", "WEBP"]) as im:
                if im.width * im.height > 16000000 or getattr(im, "n_frames", 1) != 1:
                    raise ValueError("请选择不超过 1600 万像素的单帧图片")
                buf = io.BytesIO()
                ImageOps.exif_transpose(im).convert("RGB").save(buf, format="PNG")
                buf.seek(0)
        except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
            if isinstance(exc, FileNotFoundError):
                raise InferenceError("模型文件缺失，请检查模型目录配置") from exc
            raise InferenceError(
                str(exc) if isinstance(exc, ValueError) else "图片无法解码，请换一张 PNG、JPEG 或 WebP"
            ) from exc

        with self._lock:
            detector = self._detector
            from src.dataset import extract
            from src.anomaly_scoring import anomaly_map

            start = time.perf_counter()
            features = extract(detector.model, buf, detector.device)
            middle = time.perf_counter()
            query = detector.transform(features)
            results: dict[str, Any] = {}
            for name, z in query.items():
                t = time.perf_counter()
                grid = anomaly_map(detector.banks[name], z, detector.device).reshape(32, 32)
                elapsed = time.perf_counter() - t
                if not np.isfinite(grid).all():
                    raise InferenceError("异常响应包含非有限值")
                results[name] = dict(
                    score=float(grid.max()),
                    grid=grid.tolist(),
                    search_ms=1000 * elapsed,
                )
            return dict(
                models=results,
                feature_ms=(middle - start) * 1000,
                total_ms=(time.perf_counter() - start) * 1000,
            )

    def _build_fix_hint(self) -> str:
        hints = [
            f"模型状态：{self._state}",
        ]
        if self._last_error:
            hints.append(f"最近错误：{self._last_error}")
        hints.append("请检查 models_config/config.json 中 model_root 是否正确指向原工程 ICLRA 目录。")
        hints.append("确保 demo/adapter.npy、demo/reference.npy 与 backbone/ 权重存在。")
        return "\n".join(hints)


# 全局单例
_service: InferenceService | None = None
_service_lock = threading.Lock()


def get_service() -> InferenceService:
    global _service
    with _service_lock:
        if _service is None:
            _service = InferenceService()
        return _service
