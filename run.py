# -*- coding: utf-8 -*-
"""工业图像异常检测与智能复核系统 V4.1 —— 统一启动入口。

以编程方式启动 uvicorn，并在启动时写入 PID 文件（data/backend.pid），
供「停止系统.bat」只停止本程序创建的进程，避免按端口误杀其他进程。
进程退出时自动清理 PID 文件。
"""
from __future__ import annotations

import atexit
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

PID_FILE = ROOT / "data" / "backend.pid"


def _write_pid() -> None:
    try:
        PID_FILE.parent.mkdir(parents=True, exist_ok=True)
        PID_FILE.write_text(str(os.getpid()), encoding="utf-8")
    except OSError:
        pass


def _clear_pid() -> None:
    try:
        if PID_FILE.exists():
            # 仅当 PID 属于本进程时清除，避免误删他人 PID
            if PID_FILE.read_text(encoding="utf-8").strip() == str(os.getpid()):
                PID_FILE.unlink(missing_ok=True)
    except OSError:
        pass


def main() -> None:
    import uvicorn

    from backend import config
    from backend.app import create_app

    cfg = config.CONFIG["app"]
    host = cfg.get("host", "127.0.0.1")
    port = int(cfg.get("port", 8797))

    create_app()  # 确保数据库初始化
    _write_pid()
    atexit.register(_clear_pid)

    print(f"启动 {cfg['name']} V{cfg['version']}")
    print(f"访问地址：http://{host}:{port}")
    print(f"PID 已写入 {PID_FILE}（停止请使用「停止系统.bat」）")

    try:
        uvicorn.run("backend.app:app", host=host, port=port, log_level="info")
    finally:
        _clear_pid()


if __name__ == "__main__":
    main()
