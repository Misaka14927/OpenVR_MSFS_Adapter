"""Entry point for OpenVR MSFS Adapter."""

from __future__ import annotations

import argparse
import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

import tkinter as tk


def _app_paths() -> tuple[Path, Path]:
    """Return (writable app directory, bundled resource directory)."""
    if getattr(sys, "frozen", False):
        app_dir = Path(sys.executable).resolve().parent
        resource_dir = Path(getattr(sys, "_MEIPASS", app_dir))
    else:
        app_dir = Path(__file__).resolve().parent
        resource_dir = app_dir
    return app_dir, resource_dir


def _ensure_simconnect_cfg(app_dir: Path) -> None:
    cfg = app_dir / "SimConnect.cfg"
    if cfg.exists():
        return
    cfg.write_text(
        "[SimConnect]\nProtocol=IPv4\nAddress=127.0.0.1\nPort=500\n",
        encoding="ascii",
    )


def _make_logger(log_file: Path, debug: bool) -> tuple[logging.Logger, "RingBufferLogHandler"]:
    from ovrmsfs.logutil import RingBufferLogHandler

    logger = logging.getLogger("ovrmsfs")
    logger.setLevel(logging.DEBUG if debug else logging.INFO)
    logger.propagate = False
    formatter = logging.Formatter(
        "%(asctime)s  %(levelname)-7s  %(name)s: %(message)s", "%H:%M:%S"
    )
    ring = RingBufferLogHandler(maxlen=1500)
    ring.setFormatter(formatter)
    logger.addHandler(ring)
    try:
        file_handler = RotatingFileHandler(
            log_file, maxBytes=2_000_000, backupCount=3, encoding="utf-8"
        )
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
    except OSError:
        pass
    if debug:
        stream = logging.StreamHandler()
        stream.setFormatter(formatter)
        logger.addHandler(stream)
    return logger, ring


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="OpenVR MSFS Adapter")
    parser.add_argument("--config", type=Path, default=None,
                        help="配置文件路径（默认：程序同目录 config.json）")
    parser.add_argument("--no-autostart", action="store_true",
                        help="覆盖配置，启动时不自动开始适配器")
    parser.add_argument("--debug", action="store_true", help="启用调试日志")
    args = parser.parse_args(argv)

    app_dir, resource_dir = _app_paths()
    try:
        os.chdir(app_dir)
    except OSError:
        pass
    _ensure_simconnect_cfg(app_dir)

    config_path = (args.config.resolve() if args.config else app_dir / "config.json")
    log_file = app_dir / "OpenVR_MSFS_Adapter.log"
    logger, ring_handler = _make_logger(log_file, args.debug)

    from ovrmsfs.config import ConfigError, default_config, load_config, save_config
    from ovrmsfs.engine import AdapterEngine
    from ovrmsfs.gui import MainWindow

    startup_error = ""
    config = default_config()
    try:
        if config_path.exists():
            config = load_config(config_path)
        else:
            save_config(config_path, config)
    except ConfigError as exc:
        startup_error = (
            f"配置文件无法使用，已回退为默认值：{exc}\n"
            f"原文件保留在：{config_path}"
        )
        logger.warning("配置错误: %s", exc)
        config = default_config()

    simconnect_library = resource_dir / "bin" / "SimConnect.dll"
    if not simconnect_library.exists():
        logger.error("找不到 SimConnect 客户端 DLL: %s", simconnect_library)

    root = tk.Tk()
    engine = AdapterEngine(config, str(simconnect_library), logger.getChild("engine"))
    window = MainWindow(
        root, engine, config, config_path, ring_handler, logger,
        log_file=log_file, startup_error=startup_error,
    )
    _ = window

    auto_start = bool(config["general"].get("auto_start", True))
    if auto_start and not args.no_autostart:
        engine.start()
        logger.info("按配置自动开始适配器")
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
