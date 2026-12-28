"""Read SteamVR / OpenVR controller state and poses for Pico controllers.

The Pico Connect OpenVR driver exposes the controllers as
``pico_controller`` with serial numbers ``PICO_CONTROLLER_LEFT`` /
``PICO_CONTROLLER_RIGHT`` and role hints 1 / 2.  Its own
``legacy_bindings_pico_controller.json`` maps:

* trigger -> legacy Axis1, button bit 33
* grip    -> legacy Grip (bit 2) and Axis2 (bit 34)
* stick   -> legacy Axis0

This module deliberately uses the legacy controller state API: it needs no
action manifest and works with the already-configured SteamVR input profiles.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

import openvr

from .models import ControllerInput
from .quat import quat_from_matrix


@dataclass(slots=True)
class _DeviceInfo:
    index: int
    serial: str
    model: str
    controller_type: str
    side: str
    role_hint: int


class OpenVRReader:
    def __init__(self, logger: logging.Logger | None = None) -> None:
        self.log = logger or logging.getLogger(__name__)
        self.system = None
        self.initialized = False
        self.left_device: _DeviceInfo | None = None
        self.right_device: _DeviceInfo | None = None
        self._last_scan = 0.0
        self._last_scan_left: tuple[int, str] | None = None
        self._last_scan_right: tuple[int, str] | None = None
        self._last_flags: dict[str, tuple | None] = {"left": None, "right": None}
        self.last_error = ""

    # ------------------------------------------------------------------
    # lifecycle
    # ------------------------------------------------------------------
    def connect(self) -> None:
        if self.initialized:
            return
        try:
            openvr.init(openvr.VRApplication_Background)
            system = openvr.VRSystem()
            if system is None:
                raise RuntimeError("OpenVR.init 返回成功但 VRSystem 不可用")
            self.system = system
            self.initialized = True
            self.last_error = ""
            self._last_scan = 0.0
            self._scan_devices(force=True)
            self.log.info("OpenVR 已连接")
        except Exception as exc:  # runtime startup errors come through here
            self.last_error = str(exc)
            self.system = None
            self.initialized = False
            raise

    def disconnect(self) -> None:
        if not self.initialized:
            return
        try:
            openvr.shutdown()
            self.log.info("OpenVR 已断开")
        except Exception:
            self.log.exception("关闭 OpenVR 时出错")
        finally:
            self.system = None
            self.initialized = False
            self.left_device = None
            self.right_device = None
            self._last_scan_left = None
            self._last_scan_right = None
            self._last_flags = {"left": None, "right": None}
            self._last_scan = 0.0

    # ------------------------------------------------------------------
    # device discovery
    # ------------------------------------------------------------------
    def _scan_devices(self, force: bool = False) -> None:
        if not self.initialized or self.system is None:
            return
        now = time.monotonic()
        if not force and now - self._last_scan < 1.0:
            return
        self._last_scan = now

        left: _DeviceInfo | None = None
        right: _DeviceInfo | None = None
        try:
            count = int(getattr(openvr, "k_unMaxTrackedDeviceCount", 64))
        except Exception:
            count = 64

        for index in range(count):
            try:
                device_class = self.system.getTrackedDeviceClass(index)
            except Exception:
                continue
            if device_class != openvr.TrackedDeviceClass_Controller:
                continue

            serial = self._string_property(index, openvr.Prop_SerialNumber_String)
            model = self._string_property(index, openvr.Prop_ModelNumber_String)
            controller_type = self._string_property(index, openvr.Prop_ControllerType_String)
            role_hint = self._int_property(index, openvr.Prop_ControllerRoleHint_Int32)

            side = self._side_for(role_hint, serial, model)
            if side is None:
                self.log.debug(
                    "忽略未知侧别的控制器 index=%s serial=%r model=%r role_hint=%s",
                    index, serial, model, role_hint,
                )
                continue

            info = _DeviceInfo(index, serial, model, controller_type, side, role_hint)
            if side == "left":
                left = info
            else:
                right = info

        if left is not None or self.left_device is not None:
            marker = (left.index, left.serial) if left else None
            if marker != self._last_scan_left:
                self.log.info("左手控制器: %s", self._describe(left))
                self._last_scan_left = marker
        if right is not None or self.right_device is not None:
            marker = (right.index, right.serial) if right else None
            if marker != self._last_scan_right:
                self.log.info("右手控制器: %s", self._describe(right))
                self._last_scan_right = marker

        self.left_device = left
        self.right_device = right

    @staticmethod
    def _describe(info: _DeviceInfo | None) -> str:
        if info is None:
            return "未检测到"
        return f"index={info.index} {info.controller_type} {info.serial!r} {info.model!r} role_hint={info.role_hint}"

    @staticmethod
    def _side_for(role_hint: int, serial: str, model: str) -> str | None:
        try:
            if role_hint == int(openvr.TrackedControllerRole_LeftHand):
                return "left"
            if role_hint == int(openvr.TrackedControllerRole_RightHand):
                return "right"
        except Exception:
            pass
        upper_serial = (serial or "").upper()
        upper_model = (model or "").upper()
        if "LEFT" in upper_serial or "LEFT" in upper_model:
            return "left"
        if "RIGHT" in upper_serial or "RIGHT" in upper_model:
            return "right"
        return None

    def _string_property(self, index: int, prop: int) -> str:
        try:
            value = self.system.getStringTrackedDeviceProperty(index, prop)
            return str(value) if value is not None else ""
        except Exception:
            return ""

    def _int_property(self, index: int, prop: int) -> int:
        try:
            return int(self.system.getInt32TrackedDeviceProperty(index, prop))
        except Exception:
            return 0

    # ------------------------------------------------------------------
    # polling
    # ------------------------------------------------------------------
    def read(self) -> dict[str, ControllerInput]:
        """Return fresh snapshots for both controllers (never raises for a
        single bad device; missing devices simply produce inactive snapshots).
        """
        self._scan_devices()
        snapshots: dict[str, ControllerInput] = {
            "left": ControllerInput("left"),
            "right": ControllerInput("right"),
        }
        if not self.initialized or self.system is None:
            return snapshots

        for side, info in (("left", self.left_device), ("right", self.right_device)):
            snapshot = snapshots[side]
            if info is None:
                continue
            snapshot.index = info.index
            snapshot.serial = info.serial
            snapshot.model = info.model
            snapshot.controller_type = info.controller_type
            snapshot.detected = True
            try:
                result, state, pose = self.system.getControllerStateWithPose(
                    openvr.TrackingUniverseStanding, info.index
                )
            except Exception as exc:
                self.last_error = f"读取 {side} 控制器状态失败: {exc}"
                self.log.debug(self.last_error)
                continue

            try:
                buttons = int(state.ulButtonPressed)
            except Exception:
                buttons = 0
            axes = tuple(
                (float(getattr(axis, "x", 0.0)), float(getattr(axis, "y", 0.0)))
                for axis in state.rAxis
            )
            snapshot.buttons = buttons
            snapshot.axes = axes
            snapshot.connected = bool(getattr(pose, "bDeviceIsConnected", False))
            snapshot.pose_valid = bool(getattr(pose, "bPoseIsValid", False))
            try:
                snapshot.tracking_result = int(getattr(pose, "eTrackingResult", 0))
            except Exception:
                snapshot.tracking_result = 0

            trigger_axis = axes[1][0] if len(axes) > 1 else 0.0
            grip_axis = axes[2][0] if len(axes) > 2 else 0.0
            snapshot.trigger_axis = trigger_axis
            snapshot.grip_axis = grip_axis
            if len(axes) > 0:
                snapshot.stick_x = float(axes[0][0])
                snapshot.stick_y = float(axes[0][1])

            # Pico's legacy binding turns trigger into Axis1 and grip into
            # both Grip and Axis2.  The button bits are the primary source;
            # the analog fallbacks keep this working if a driver revision
            # omits the synthetic button bit.
            trigger = bool(buttons & (1 << int(openvr.k_EButton_Axis1)))
            grip = bool(
                (buttons & (1 << int(openvr.k_EButton_Grip)))
                or (buttons & (1 << int(openvr.k_EButton_Axis2)))
            )
            if trigger_axis > 0.5:
                trigger = True
            if grip_axis > 0.5:
                grip = True
            if len(axes) > 2 and abs(axes[2][1]) > 0.5:
                grip = True
            snapshot.trigger = trigger
            snapshot.grip = grip

            flags = (
                snapshot.connected, snapshot.pose_valid, snapshot.trigger,
                snapshot.grip,
            )
            if flags != self._last_flags.get(side):
                self._last_flags[side] = flags
                self.log.debug(
                    "%s 控制器状态: connected=%s pose=%s trigger=%s grip=%s "
                    "buttons=0x%X axis1=%.2f axis2=%.2f stick=(%.2f, %.2f)",
                    side, snapshot.connected, snapshot.pose_valid,
                    snapshot.trigger, snapshot.grip, snapshot.buttons,
                    trigger_axis, grip_axis, snapshot.stick_x, snapshot.stick_y,
                )

            if snapshot.pose_valid:
                try:
                    matrix = pose.mDeviceToAbsoluteTracking.m
                    snapshot.position = (
                        float(matrix[0][3]),
                        float(matrix[1][3]),
                        float(matrix[2][3]),
                    )
                    snapshot.orientation = quat_from_matrix(matrix)
                except Exception:
                    snapshot.pose_valid = False
                    snapshot.position = None
                    snapshot.orientation = None
            else:
                snapshot.position = None
                snapshot.orientation = None

        return snapshots
