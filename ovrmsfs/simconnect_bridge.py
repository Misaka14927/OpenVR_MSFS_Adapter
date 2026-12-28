"""Thin wrapper around the Python SimConnect package used by MSFS 2024.

The open-source ``SimConnect`` package (pip name ``SimConnect``) includes a
64-bit SimConnect client DLL and the standard SimConnect event ID list.  This
bridge maps the names selected in the GUI to client events and exposes the
small simulator interface used by :class:`ovrmsfs.mapping.MappingEngine`.
"""

from __future__ import annotations

import logging
import time
from ctypes.wintypes import DWORD
from pathlib import Path
from typing import Optional

from SimConnect import AircraftRequests
from SimConnect import SimConnect as PySimConnect


def _clamp(value: float, low: float, high: float) -> float:
    return low if value < low else high if value > high else value


def throttle_axis_value(percent: float) -> int:
    """Convert a throttle percentage to an AXIS_THROTTLEx_SET value.

    MSFS' AXIS_THROTTLEx_SET event is a bipolar axis, *not* the unipolar
    THROTTLEx_SET event: -16383 is idle, 0 is the middle of the axis and
    +16383 is full forward.  Sending 0 for "idle" (an easy mistake) leaves a
    jet at roughly half throttle.  Negative percentages are allowed for
    reverse thrust and are mapped below the documented forward span; the
    result is clamped to a full signed 16-bit axis value.
    """
    value = round(_clamp(percent, -100.0, 100.0) / 100.0 * 32766.0 - 16383.0)
    return int(_clamp(value, -32768, 16383))


class SimConnectBridge:
    def __init__(self, config: dict, library_path: str | Path,
                 logger: logging.Logger | None = None) -> None:
        self.config = config
        self.library_path = str(library_path)
        self.log = logger or logging.getLogger(__name__)
        self.sm = None
        self.aq = None
        self.connected = False
        self.last_error = ""
        self._events: dict[str, object] = {}
        self._config_events = config["simconnect"]

    # ------------------------------------------------------------------
    # connection
    # ------------------------------------------------------------------
    def _required_event_names(self) -> list[str]:
        names: list[str] = []
        for key in (
            "aileron_event", "elevator_event", "rudder_event", "throttle1_event",
            "throttle2_event", "toga_event", "at_disconnect_event",
            "reverse_event", "reverse_release_event",
        ):
            name = str(self._config_events.get(key, "")).strip()
            if name and name not in names:
                names.append(name)
        return names

    def _map_events(self) -> None:
        self._events.clear()
        if self.sm is None:
            return
        for name in self._required_event_names():
            try:
                event_id = self.sm.map_to_sim_event(name.encode("ascii"))
            except Exception as exc:
                self.last_error = f"映射 SimConnect 事件 {name!r} 失败: {exc}"
                self.log.warning(self.last_error)
                continue
            if event_id is None:
                self.last_error = f"SimConnect 不接受事件名 {name!r}"
                self.log.warning(self.last_error)
                continue
            self._events[name] = event_id
        self.log.info("已映射 SimConnect 事件: %s", ", ".join(self._events))

    def connect(self) -> bool:
        if self.connected and self.is_alive():
            return True
        self.disconnect()
        try:
            # The package's constructor calls SimConnect_Open and waits for the
            # OPEN message.  With the Steam build of MSFS 2024 this succeeds as
            # soon as the simulator's local SimConnect server is up.
            sm = PySimConnect(library_path=self.library_path)
        except Exception as exc:
            self.last_error = f"无法连接 MSFS SimConnect: {exc}"
            self.log.debug(self.last_error)
            self.sm = None
            self.connected = False
            return False

        ok = bool(getattr(sm, "ok", False))
        thread = getattr(sm, "timerThread", None)
        if not ok or thread is None or not thread.is_alive():
            self.last_error = "MSFS SimConnect 未返回连接确认（游戏可能尚未启动）"
            self._safe_close(sm, thread)
            self.sm = None
            self.connected = False
            return False

        self.sm = sm
        self.aq = AircraftRequests(sm, _time=0, _attemps=4)
        self.connected = True
        self.last_error = ""
        self._map_events()
        self.log.info("MSFS SimConnect 已连接")
        return True

    def apply_config(self, config: dict) -> None:
        """Change event-name mapping without reconnecting."""
        self.config = config
        self._config_events = config["simconnect"]
        if self.connected:
            self._map_events()

    @staticmethod
    def _safe_close(sm, thread=None) -> None:
        try:
            if thread is not None and thread.is_alive():
                try:
                    sm.quit = 1
                except Exception:
                    pass
                thread.join(timeout=1.0)
            try:
                sm.dll.Close(sm.hSimConnect)
            except Exception:
                pass
        except Exception:
            pass

    def is_alive(self) -> bool:
        if not self.connected or self.sm is None:
            return False
        thread = getattr(self.sm, "timerThread", None)
        if thread is None or not thread.is_alive():
            return False
        if int(getattr(self.sm, "quit", 0) or 0) != 0:
            return False
        return True

    def disconnect(self) -> None:
        sm = self.sm
        self.connected = False
        self.aq = None
        self._events.clear()
        if sm is not None:
            self._safe_close(sm, getattr(sm, "timerThread", None))
            self.log.info("MSFS SimConnect 已断开")
        self.sm = None

    # ------------------------------------------------------------------
    # event dispatch
    # ------------------------------------------------------------------
    def _event_id(self, name: str):
        if not name:
            return None
        event_id = self._events.get(name)
        if event_id is not None:
            return event_id
        if self.sm is None:
            return None
        try:
            event_id = self.sm.map_to_sim_event(name.encode("ascii"))
        except Exception as exc:
            self.last_error = f"映射事件 {name!r} 失败: {exc}"
            return None
        if event_id is None:
            self.last_error = f"SimConnect 不接受事件名 {name!r}"
            return None
        self._events[name] = event_id
        return event_id

    def send_event(self, name: str, value: int = 0) -> bool:
        if not self.connected or self.sm is None:
            return False
        event_id = self._event_id(name)
        if event_id is None:
            return False
        try:
            ok = self.sm.send_event(event_id, DWORD(int(value) & 0xFFFFFFFF))
        except Exception as exc:
            self.last_error = f"发送 SimConnect 事件 {name!r} 失败: {exc}"
            self.log.debug(self.last_error)
            return False
        if not ok:
            self.last_error = f"SimConnect 拒绝事件 {name!r} (value={value})"
            return False
        return True

    # ------------------------------------------------------------------
    # semantic controls
    # ------------------------------------------------------------------
    def set_aileron(self, value: float) -> None:
        self.send_event(self._config_events["aileron_event"],
                        int(round(_clamp(value, -1.0, 1.0) * 16383.0)))

    def set_elevator(self, value: float) -> None:
        self.send_event(self._config_events["elevator_event"],
                        int(round(_clamp(value, -1.0, 1.0) * 16383.0)))

    def set_rudder(self, value: float) -> None:
        self.send_event(self._config_events["rudder_event"],
                        int(round(_clamp(value, -1.0, 1.0) * 16383.0)))

    def set_throttle_pct(self, percent: float) -> None:
        # AXIS_THROTTLEx_SET is centered: -16383 = idle, 0 = middle,
        # +16383 = full forward.  The old 0..16383 scaling left throttles
        # stuck near the middle and made idle impossible.
        value = throttle_axis_value(percent)
        self.send_event(self._config_events["throttle1_event"], value)
        self.send_event(self._config_events["throttle2_event"], value)

    def read_throttle_pct(self) -> Optional[float]:
        if not self.connected or self.aq is None:
            return None
        values: list[float] = []
        try:
            for engine in (1, 2):
                value = self.aq.get(f"GENERAL_ENG_THROTTLE_LEVER_POSITION:{engine}")
                if value is not None:
                    values.append(float(value))
        except Exception as exc:
            self.last_error = f"读取油门位置失败: {exc}"
            self.log.debug(self.last_error)
            return None
        if not values:
            return None
        return sum(values) / len(values)

    def _read_bool(self, name: str) -> Optional[bool]:
        if not self.connected or self.aq is None:
            return None
        try:
            value = self.aq.get(name)
        except Exception:
            return None
        return None if value is None else bool(value)

    def read_autothrottle_state(self) -> Optional[tuple[bool | None, bool | None]]:
        """Return (armed, active) for the autothrottle, for diagnostics."""
        if not self.connected or self.aq is None:
            return None
        armed = self._read_bool("AUTOPILOT_THROTTLE_ARM")
        active = self._read_bool("AUTOTHROTTLE_ACTIVE")
        if armed is None and active is None:
            return None
        return armed, active

    def trigger_toga(self) -> None:
        self.send_event(self._config_events["toga_event"], 0)

    def trigger_at_disconnect(self) -> None:
        self.send_event(self._config_events["at_disconnect_event"], 0)

    def trigger_reverse_start(self) -> None:
        self.send_event(self._config_events["reverse_event"], 0)

    def trigger_reverse_stop(self) -> None:
        release_event = str(self._config_events.get("reverse_release_event", "") or "").strip()
        if release_event:
            self.send_event(release_event, 0)
