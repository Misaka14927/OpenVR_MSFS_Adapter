"""Configuration schema, defaults, loading, saving and validation."""

from __future__ import annotations

import copy
import json
import numbers
import os
from pathlib import Path
from typing import Any

CONFIG_VERSION = 1
CONFIG_FILENAME = "config.json"

DEFAULT_CONFIG: dict[str, Any] = {
    "config_version": CONFIG_VERSION,
    "general": {
        "auto_start": True,
        "update_hz": 60,
        "yoke_enabled": True,
        "throttle_enabled": True,
        "gestures_enabled": True,
        "yoke_grab_button": "grip",
        "throttle_grab_button": "grip",
        # 0 = user is assumed to face OpenVR -Z.  Rotate this if the room is
        # set up with a different forward direction.
        "forward_yaw_deg": 0.0,
    },
    # Boeing = current scheme: left grip + translation acts as a yoke.
    # Airbus = VAU320-like sidestick: left grip + wrist rotation acts as
    # roll/pitch and left/right translation acts as rudder.
    "control": {
        "mode": "boeing",              # "boeing" or "airbus"
    },
    "boeing_rudder": {
        "source": "off",               # optional extra centered stick axis
        "invert": False,
        "deadzone": 0.02,
        "sensitivity": 1.0,
        "smoothing_ms": 25.0,
    },
    "airbus": {
        "max_pitch_deg": 30.0,
        "max_roll_deg": 30.0,
        "deadzone_deg": 1.5,
        "sensitivity": 1.0,
        "smoothing_ms": 25.0,
        "invert_pitch": True,
        "invert_roll": True,
        "auto_center": True,
        "return_ms": 250.0,
        # "world" = VAU320/SaccFlight-style rotation delta in the
        # room/pilot frame; "controller" = relative to the initial
        # grip orientation of the controller.
        "rotation_frame": "world",
        "rudder_enabled": True,
        "rudder_travel_m": 0.10,
        "rudder_deadzone_m": 0.003,
        "rudder_sensitivity": 1.0,
        "rudder_smoothing_ms": 25.0,
        "rudder_invert": False,
        "rudder_auto_center": True,
        "rudder_return_ms": 250.0,
        # A pure rotation about the controller's own centre should not
        # push the throttles/rudder.  While angular motion exceeds the
        # threshold, lateral drift is re-anchored and ignored.
        "rudder_ignore_rotation": True,
        "rudder_rotation_threshold_dps": 15.0,
        "rudder_rotation_hold_ms": 150.0,
        # Lateral drift smaller than this while rotating is treated as
        # rotation-induced movement, not as a Rudder command.  Larger
        # intentional lateral translations still drive Rudder.
        "rudder_rotation_slip_m": 0.02,
        # Pico controller tracking origin is offset from the hand/wrist
        # rotation centre.  Offsets are in the controller's local frame
        # (metres).  Rudder uses position + R(q) * offset, so rotating about
        # the hand centre does not look like lateral translation.
        "rudder_pivot_x_m": 0.0,
        "rudder_pivot_y_m": 0.038,
        "rudder_pivot_z_m": 0.108,
    },
    "yoke": {
        # Boeing-mode Yoke roll abstraction:
        # "vertical" = left semicircle: up = full right roll, down = full
        #              left roll; horizontal component is ignored.
        # "horizontal" = legacy left/right translation.
        "roll_axis": "vertical",
        "roll_travel_m": 0.12,
        "travel_m": 0.18,       # pitch (push/pull) travel
        "deadzone_m": 0.003,
        "sensitivity": 1.0,
        "invert_roll": True,
        "invert_pitch": True,
        "smoothing_ms": 25.0,
        "auto_center": True,
        "return_ms": 250.0,
    },
    "throttle": {
        "travel_m": 0.18,
        "deadzone_m": 0.003,
        "sensitivity": 1.0,
        "invert": False,
        "min_pct": 0.0,
        "max_pct": 100.0,
        "smoothing_ms": 30.0,
        "read_sim_at_grab": True,
    },
    "gestures": {
        "trigger_button": "trigger",
        "click_max_press_ms": 280.0,
        "multi_click_window_ms": 380.0,
        "double_action": "TOGA",
        "triple_action": "AT_DISCONNECT",
        "reverse_enabled": True,
        # 0 means the pull itself is enough (hold trigger + pull back), as in
        # the VAU320-style gesture.  Can be raised in the GUI if desired.
        "reverse_long_press_ms": 0.0,
        "reverse_pull_m": 0.12,
        # Like VAU320's reverser: only allow reverse when the throttles are at
        # idle.  This also prevents the reverse gesture from firing while the
        # takeoff throttles are advanced.
        "reverse_require_idle": True,
        "reverse_idle_max_pct": 5.0,
        "reverse_mode": "axis",       # "axis" or "event"
        "reverse_pct": -25.0,         # negative percentage for reverse thrust
        "reverse_restore_pct": 0.0,   # throttle setting after the reverse gesture
    },
    "simconnect": {
        "aileron_event": "AXIS_AILERONS_SET",
        "elevator_event": "AXIS_ELEVATOR_SET",
        "rudder_event": "AXIS_RUDDER_SET",
        "throttle1_event": "AXIS_THROTTLE1_SET",
        "throttle2_event": "AXIS_THROTTLE2_SET",
        "toga_event": "AUTO_THROTTLE_TO_GA",
        "at_disconnect_event": "AUTO_THROTTLE_DISCONNECT",
        "reverse_event": "THROTTLE_REVERSE_THRUST",
        "reverse_release_event": "",
    },
}

_ACTION_VALUES = ("TOGA", "AT_DISCONNECT", "NONE")
_BUTTON_VALUES = ("grip", "trigger")
_REVERSE_MODE_VALUES = ("axis", "event")
_BOOL_PATHS = (
    "general.auto_start",
    "general.yoke_enabled",
    "general.throttle_enabled",
    "general.gestures_enabled",
    "yoke.invert_roll",
    "yoke.invert_pitch",
    "yoke.auto_center",
    "throttle.invert",
    "throttle.read_sim_at_grab",
    "boeing_rudder.invert",
    "airbus.invert_pitch",
    "airbus.invert_roll",
    "airbus.auto_center",
    "airbus.rudder_enabled",
    "airbus.rudder_invert",
    "airbus.rudder_auto_center",
    "airbus.rudder_ignore_rotation",
    "gestures.reverse_enabled",
    "gestures.reverse_require_idle",
)
_NUMERIC_PATHS: dict[str, tuple[float, float]] = {
    "general.update_hz": (20.0, 120.0),
    "general.forward_yaw_deg": (-180.0, 180.0),
    "boeing_rudder.deadzone": (0.0, 0.50),
    "boeing_rudder.sensitivity": (0.1, 3.0),
    "boeing_rudder.smoothing_ms": (0.0, 500.0),
    "airbus.max_pitch_deg": (5.0, 90.0),
    "airbus.max_roll_deg": (5.0, 90.0),
    "airbus.deadzone_deg": (0.0, 20.0),
    "airbus.sensitivity": (0.1, 3.0),
    "airbus.smoothing_ms": (0.0, 500.0),
    "airbus.return_ms": (20.0, 2000.0),
    "airbus.rudder_travel_m": (0.03, 0.50),
    "airbus.rudder_deadzone_m": (0.0, 0.10),
    "airbus.rudder_sensitivity": (0.1, 3.0),
    "airbus.rudder_smoothing_ms": (0.0, 500.0),
    "airbus.rudder_return_ms": (20.0, 2000.0),
    "airbus.rudder_rotation_threshold_dps": (1.0, 360.0),
    "airbus.rudder_rotation_hold_ms": (0.0, 1000.0),
    "airbus.rudder_rotation_slip_m": (0.0, 0.20),
    "airbus.rudder_pivot_x_m": (-0.50, 0.50),
    "airbus.rudder_pivot_y_m": (-0.50, 0.50),
    "airbus.rudder_pivot_z_m": (-0.50, 0.50),
    "yoke.roll_travel_m": (0.03, 0.80),
    "yoke.travel_m": (0.03, 0.80),
    "yoke.deadzone_m": (0.0, 0.10),
    "yoke.sensitivity": (0.1, 5.0),
    "yoke.smoothing_ms": (0.0, 500.0),
    "yoke.return_ms": (20.0, 2000.0),
    "throttle.travel_m": (0.03, 0.80),
    "throttle.deadzone_m": (0.0, 0.10),
    "throttle.sensitivity": (0.1, 5.0),
    "throttle.min_pct": (0.0, 100.0),
    "throttle.max_pct": (0.0, 100.0),
    "throttle.smoothing_ms": (0.0, 500.0),
    "gestures.click_max_press_ms": (50.0, 1000.0),
    "gestures.multi_click_window_ms": (100.0, 1500.0),
    "gestures.reverse_long_press_ms": (0.0, 5000.0),
    "gestures.reverse_pull_m": (0.01, 0.50),
    "gestures.reverse_idle_max_pct": (0.0, 100.0),
    "gestures.reverse_pct": (-100.0, 0.0),
    "gestures.reverse_restore_pct": (0.0, 100.0),
}
_ENUM_PATHS = {
    "control.mode": ("boeing", "airbus"),
    "airbus.rotation_frame": ("world", "controller"),
    "yoke.roll_axis": ("vertical", "horizontal"),
    "boeing_rudder.source": (
        "off", "left_stick_x", "left_stick_y", "right_stick_x", "right_stick_y"
    ),
    "general.yoke_grab_button": _BUTTON_VALUES,
    "general.throttle_grab_button": _BUTTON_VALUES,
    "gestures.trigger_button": _BUTTON_VALUES,
    "gestures.double_action": _ACTION_VALUES,
    "gestures.triple_action": _ACTION_VALUES,
    "gestures.reverse_mode": _REVERSE_MODE_VALUES,
}
_OPTIONAL_EVENT_PATHS = ("simconnect.reverse_release_event",)
_REQUIRED_EVENT_PATHS = (
    "simconnect.aileron_event",
    "simconnect.elevator_event",
    "simconnect.rudder_event",
    "simconnect.throttle1_event",
    "simconnect.throttle2_event",
    "simconnect.toga_event",
    "simconnect.at_disconnect_event",
    "simconnect.reverse_event",
)


class ConfigError(ValueError):
    """Raised when a configuration value is missing or invalid."""


def default_config() -> dict[str, Any]:
    return copy.deepcopy(DEFAULT_CONFIG)


def merge_config(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge *override* into a copy of *base*."""
    result = copy.deepcopy(base)
    if not isinstance(override, dict):
        return result
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = merge_config(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def _get_path(config: dict[str, Any], path: str) -> Any:
    node: Any = config
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            raise ConfigError(f"缺少配置字段: {path}")
        node = node[part]
    return node


def _is_number(value: Any) -> bool:
    return isinstance(value, numbers.Real) and not isinstance(value, bool)


def validate_config(config: dict[str, Any]) -> None:
    """Validate a complete configuration dictionary in place.

    Raises ConfigError with a human-readable message on the first problem.
    """
    if not isinstance(config, dict):
        raise ConfigError("配置根节点必须是一个对象")

    for path in _BOOL_PATHS:
        if not isinstance(_get_path(config, path), bool):
            raise ConfigError(f"{path} 必须是 true/false")

    for path, (low, high) in _NUMERIC_PATHS.items():
        value = _get_path(config, path)
        if not _is_number(value):
            raise ConfigError(f"{path} 必须是数字")
        if not (low <= float(value) <= high):
            raise ConfigError(f"{path} 超出范围 {low:g}..{high:g}（当前 {value}）")

    for path, allowed in _ENUM_PATHS.items():
        value = _get_path(config, path)
        if value not in allowed:
            raise ConfigError(f"{path} 必须是 {', '.join(allowed)} 之一（当前 {value!r}）")

    throttle = config["throttle"]
    if not (float(throttle["min_pct"]) < float(throttle["max_pct"])):
        raise ConfigError("throttle.min_pct 必须小于 throttle.max_pct")

    for path in _REQUIRED_EVENT_PATHS:
        value = _get_path(config, path)
        if not isinstance(value, str) or not value.strip():
            raise ConfigError(f"{path} 不能为空")
        _validate_event_name(path, value)

    for path in _OPTIONAL_EVENT_PATHS:
        value = _get_path(config, path)
        if not isinstance(value, str):
            raise ConfigError(f"{path} 必须是字符串")
        if value.strip():
            _validate_event_name(path, value)


def _validate_event_name(path: str, value: str) -> None:
    try:
        encoded = value.encode("ascii")
    except UnicodeEncodeError as exc:
        raise ConfigError(f"{path} 必须是 ASCII 的 SimConnect 事件名: {value!r}") from exc
    if b"\x00" in encoded or any(chr(b).isspace() for b in encoded) and value.strip() != value:
        raise ConfigError(f"{path} 不能包含前导/尾随空白或空字符")


def load_config(path: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """Load a config file, merging omitted fields with defaults.

    If the file does not exist, defaults are returned.  Invalid JSON or invalid
    values raise ConfigError so the caller can report the exact problem.
    """
    config = default_config()
    if path is not None:
        p = Path(path)
        if p.exists():
            try:
                raw = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise ConfigError(f"无法读取配置文件 {p}: {exc}") from exc
            if not isinstance(raw, dict):
                raise ConfigError(f"配置文件 {p} 的根节点必须是对象")
            config = merge_config(config, raw)
    validate_config(config)
    return config


def save_config(path: str | os.PathLike[str], config: dict[str, Any]) -> None:
    """Validate and atomically write *config* as UTF-8 JSON."""
    validate_config(config)
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, p)
