"""Background service that connects OpenVR and SimConnect and runs the mapping."""

from __future__ import annotations

import copy
import logging
import queue
import threading
import time
from typing import Optional

from .mapping import MappingEngine
from .models import AdapterStatus, ControllerInput
from .openvr_reader import OpenVRReader
from .simconnect_bridge import SimConnectBridge
from .winutil import msfs_process_running


class AdapterEngine:
    """Owns the OpenVR/SimConnect connections and the mapping thread.

    All device and SimConnect calls happen on the background thread.  The GUI
    only polls :meth:`get_status` and submits small commands through a queue.
    """

    def __init__(self, config: dict, simconnect_library: str,
                 logger: logging.Logger | None = None) -> None:
        self.config = copy.deepcopy(config)
        self.simconnect_library = simconnect_library
        self.log = logger or logging.getLogger("ovrmsfs.engine")
        self._status_lock = threading.Lock()
        self._status = AdapterStatus()
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._commands: "queue.Queue[tuple[str, object]]" = queue.Queue()
        self._reader: Optional[OpenVRReader] = None
        self._sim: Optional[SimConnectBridge] = None
        self._mapping: Optional[MappingEngine] = None
        self._last_ovr_error_log = ""
        self._last_sim_error_log = ""

    # ------------------------------------------------------------------
    # public API
    # ------------------------------------------------------------------
    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.running:
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run, name="OpenVR-MSFS-Adapter", daemon=True
        )
        self._thread.start()

    def stop(self, timeout: float = 4.0) -> None:
        thread = self._thread
        if thread is None:
            return
        self._stop_event.set()
        thread.join(timeout=timeout)
        if thread.is_alive():
            self.log.warning("适配器线程未能在 %.1f 秒内退出", timeout)

    def submit(self, command: str, payload: object = None) -> None:
        self._commands.put((command, payload))

    def apply_config(self, config: dict) -> None:
        self.config = copy.deepcopy(config)
        if self.running:
            self.submit("apply_config", self.config)

    def get_status(self) -> AdapterStatus:
        with self._status_lock:
            return copy.deepcopy(self._status)

    def get_reader(self) -> OpenVRReader | None:
        return self._reader

    # ------------------------------------------------------------------
    # thread body
    # ------------------------------------------------------------------
    def _run(self) -> None:
        log = self.log
        reader = OpenVRReader(log)
        sim = SimConnectBridge(self.config, self.simconnect_library, log)
        mapping = MappingEngine(self.config, sim, log)
        self._reader = reader
        self._sim = sim
        self._mapping = mapping
        log.info("适配器线程启动")

        next_ovr_attempt = 0.0
        next_sim_attempt = 0.0
        next_at_read = 0.0
        at_state: Optional[tuple[bool | None, bool | None]] = None
        zero_left = ControllerInput("left")
        zero_right = ControllerInput("right")
        last_states = {"left": zero_left, "right": zero_right}

        try:
            while not self._stop_event.is_set():
                now = time.monotonic()
                self._drain_commands()
                # A config change replaces self._mapping; keep the loop's
                # local reference in sync, otherwise new settings are applied
                # to a MappingEngine the loop never calls.
                if self._mapping is not None:
                    mapping = self._mapping

                # --- OpenVR connection -----------------------------------
                if not reader.initialized and now >= next_ovr_attempt:
                    try:
                        reader.connect()
                    except Exception as exc:
                        message = str(exc)
                        if message != self._last_ovr_error_log:
                            log.warning("OpenVR 连接失败: %s", exc)
                            self._last_ovr_error_log = message
                        next_ovr_attempt = time.monotonic() + 2.0
                    else:
                        self._last_ovr_error_log = ""
                        next_ovr_attempt = 0.0

                # --- SimConnect connection -------------------------------
                if sim.connected and not sim.is_alive():
                    log.warning("SimConnect 连接已丢失，准备重连")
                    sim.disconnect()
                if not sim.connected and now >= next_sim_attempt:
                    if not msfs_process_running():
                        if self._last_sim_error_log != "MSFS 进程未运行":
                            log.info("MSFS 2024 未运行，等待启动")
                            self._last_sim_error_log = "MSFS 进程未运行"
                        sim.last_error = "等待 MSFS 2024 启动"
                        next_sim_attempt = time.monotonic() + 2.0
                    elif sim.connect():
                        next_sim_attempt = 0.0
                        self._last_sim_error_log = ""
                    else:
                        message = sim.last_error or "未知错误"
                        if message != self._last_sim_error_log:
                            log.warning("SimConnect 不可用: %s", message)
                            self._last_sim_error_log = message
                        next_sim_attempt = time.monotonic() + 2.5

                # --- autothrottle diagnostic status ---------------------
                if not sim.connected:
                    at_state = None
                elif now >= next_at_read:
                    at_state = sim.read_autothrottle_state()
                    next_at_read = time.monotonic() + 0.75

                # --- read controllers -----------------------------------
                if reader.initialized:
                    try:
                        last_states = reader.read()
                    except Exception as exc:
                        log.exception("读取 OpenVR 控制器失败: %s", exc)
                        try:
                            reader.disconnect()
                        except Exception:
                            pass
                        last_states = {"left": ControllerInput("left"),
                                       "right": ControllerInput("right")}
                        next_ovr_attempt = time.monotonic() + 2.0
                else:
                    last_states = {"left": ControllerInput("left"),
                                   "right": ControllerInput("right")}

                left = last_states.get("left", zero_left)
                right = last_states.get("right", zero_right)

                # --- mapping ---------------------------------------------
                telemetry = mapping.update(left, right, now)
                self._publish_status(reader, sim, left, right, telemetry, now, at_state)

                # --- pacing -------------------------------------------------
                hz = float(self.config["general"].get("update_hz", 60))
                hz = max(20.0, min(120.0, hz))
                elapsed = time.monotonic() - now
                delay = max(0.0, 1.0 / hz - elapsed)
                if delay > 0.0:
                    self._stop_event.wait(delay)
        except Exception:
            log.exception("适配器线程异常退出")
            self._publish_error("适配器线程异常退出，详见日志")
        finally:
            # Release the aircraft controls before closing the transports.
            try:
                mapping.release_all()
            except Exception:
                log.exception("释放映射状态时出错")
            try:
                sim.disconnect()
            except Exception:
                log.exception("关闭 SimConnect 时出错")
            try:
                reader.disconnect()
            except Exception:
                log.exception("关闭 OpenVR 时出错")
            self._reader = None
            self._sim = None
            self._mapping = None
            with self._status_lock:
                self._status.running = False
                self._status.ovr_connected = False
                self._status.sim_connected = False
            log.info("适配器线程停止")

    # ------------------------------------------------------------------
    # commands
    # ------------------------------------------------------------------
    def _drain_commands(self) -> None:
        sim = self._sim
        mapping = self._mapping
        while True:
            try:
                command, payload = self._commands.get_nowait()
            except queue.Empty:
                break
            if command == "apply_config" and isinstance(payload, dict):
                log = self.log
                try:
                    if mapping is not None:
                        mapping.release_all()
                    self.config = copy.deepcopy(payload)
                    if sim is not None:
                        sim.apply_config(self.config)
                    self._mapping = MappingEngine(self.config, sim, log)
                    mapping = self._mapping
                    log.info("映射配置已应用")
                except Exception:
                    log.exception("应用配置失败")
            elif command == "test_toga" and sim is not None:
                sim.trigger_toga()
                self.log.info("已发送测试 TOGA")
            elif command == "test_at_disconnect" and sim is not None:
                sim.trigger_at_disconnect()
                self.log.info("已发送测试 A/T 断开")
            elif command == "recenter":
                if mapping is not None:
                    mapping.release_all()
                self.log.info("已释放抓取并回中 Yoke")
            else:
                self.log.warning("未知命令: %s", command)

    # ------------------------------------------------------------------
    # status helpers
    # ------------------------------------------------------------------
    def _publish_status(self, reader: OpenVRReader, sim: SimConnectBridge,
                        left: ControllerInput, right: ControllerInput,
                        telemetry, now: float,
                        at_state: Optional[tuple[bool | None, bool | None]] = None) -> None:
        at_armed, at_active = at_state if at_state is not None else (None, None)
        status = AdapterStatus(
            running=True,
            ovr_connected=bool(reader.initialized),
            sim_connected=bool(sim.connected),
            left=left,
            right=right,
            yoke_aileron=float(telemetry.aileron),
            yoke_elevator=float(telemetry.elevator),
            rudder=float(telemetry.rudder),
            throttle_pct=float(telemetry.throttle_pct),
            left_grab=bool(telemetry.left_grab),
            right_grab=bool(telemetry.right_grab),
            reverse_active=bool(telemetry.reverse_active),
            trigger_down=bool(telemetry.trigger_down),
            click_count=int(telemetry.click_count),
            click_window_ms=int(telemetry.click_window_ms),
            last_action=str(telemetry.last_action),
            last_event=str(telemetry.last_event),
            autothrottle_armed=at_armed,
            autothrottle_active=at_active,
            ovr_error=str(reader.last_error or ""),
            sim_error=str(sim.last_error or ""),
            last_error=str(sim.last_error or reader.last_error or ""),
            updated_monotonic=now,
        )
        with self._status_lock:
            self._status = status

    def _publish_error(self, message: str) -> None:
        with self._status_lock:
            self._status.last_error = message
            self._status.updated_monotonic = time.monotonic()
