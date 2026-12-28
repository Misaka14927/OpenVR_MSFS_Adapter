"""Pure mapping logic: grab gestures, relative pose mapping and trigger gestures.

This module has no OpenVR or SimConnect dependency.  It is deliberately kept
separate so the gesture rules can be unit-tested and the GUI can show live
values without touching the device APIs.
"""

from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass
from typing import Optional, Protocol, Tuple

from .models import ControllerInput
from .quat import quat_conjugate, quat_mul, quat_rotate


class SimulatorAPI(Protocol):
    def set_aileron(self, value: float) -> None: ...
    def set_elevator(self, value: float) -> None: ...
    def set_rudder(self, value: float) -> None: ...
    def set_throttle_pct(self, percent: float) -> None: ...
    def read_throttle_pct(self) -> Optional[float]: ...
    def read_autothrottle_state(self) -> Optional[tuple[bool | None, bool | None]]: ...
    def trigger_toga(self) -> None: ...
    def trigger_at_disconnect(self) -> None: ...
    def trigger_reverse_start(self) -> None: ...
    def trigger_reverse_stop(self) -> None: ...


@dataclass
class MappingTelemetry:
    aileron: float = 0.0
    elevator: float = 0.0
    rudder: float = 0.0
    throttle_pct: float = 0.0
    left_grab: bool = False
    right_grab: bool = False
    reverse_active: bool = False
    trigger_down: bool = False
    click_count: int = 0
    click_window_ms: int = 0
    last_action: str = ""
    last_event: str = ""


def _clamp(value: float, low: float, high: float) -> float:
    return low if value < low else high if value > high else value


def _dot(a: Tuple[float, float, float], b: Tuple[float, float, float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


class MappingEngine:
    """State machine for one controller pair.

    Default physical model (all values configurable in the GUI):

    * left-hand grip grab: drag hand forward/back -> elevator, left/right ->
      aileron;
    * right-hand grip grab: drag hand forward/back -> both throttles;
    * hold the right trigger and pull the hand back (with the throttles near
      idle, VAU320-style) -> reverse thrust until the trigger is released;
    * two / three short right-trigger clicks -> TOGA / A/T disconnect.
    """

    def __init__(self, config: dict, sim: SimulatorAPI | None = None,
                 logger: logging.Logger | None = None) -> None:
        self.config = config
        self.sim = sim
        self.log = logger or logging.getLogger(__name__)

        general = config["general"]
        yoke = config["yoke"]
        throttle = config["throttle"]
        gestures = config["gestures"]

        self.yoke_enabled = bool(general["yoke_enabled"])
        self.throttle_enabled = bool(general["throttle_enabled"])
        self.gestures_enabled = bool(general["gestures_enabled"])
        self.yoke_grab_button = str(general["yoke_grab_button"])
        self.throttle_grab_button = str(general["throttle_grab_button"])
        self.forward_yaw_rad = math.radians(float(general["forward_yaw_deg"]))

        self.yoke_travel_m = float(yoke["travel_m"])
        self.yoke_roll_axis = str(yoke["roll_axis"])
        self.yoke_roll_travel_m = float(yoke["roll_travel_m"])
        self.yoke_deadzone_m = float(yoke["deadzone_m"])
        self.yoke_sensitivity = float(yoke["sensitivity"])
        self.yoke_invert_roll = bool(yoke["invert_roll"])
        self.yoke_invert_pitch = bool(yoke["invert_pitch"])
        self.yoke_smoothing_s = float(yoke["smoothing_ms"]) / 1000.0
        self.yoke_auto_center = bool(yoke["auto_center"])
        self.yoke_return_s = float(yoke["return_ms"]) / 1000.0

        self.throttle_travel_m = float(throttle["travel_m"])
        self.throttle_deadzone_m = float(throttle["deadzone_m"])
        self.throttle_sensitivity = float(throttle["sensitivity"])
        self.throttle_invert = bool(throttle["invert"])
        self.throttle_min_pct = float(throttle["min_pct"])
        self.throttle_max_pct = float(throttle["max_pct"])
        self.throttle_smoothing_s = float(throttle["smoothing_ms"]) / 1000.0
        self.throttle_read_sim = bool(throttle["read_sim_at_grab"])

        self.trigger_button = str(gestures["trigger_button"])
        self.click_max_press_s = float(gestures["click_max_press_ms"]) / 1000.0
        self.multi_click_window_s = float(gestures["multi_click_window_ms"]) / 1000.0
        self.double_action = str(gestures["double_action"])
        self.triple_action = str(gestures["triple_action"])
        self.reverse_enabled = bool(gestures["reverse_enabled"])
        self.reverse_long_press_s = float(gestures["reverse_long_press_ms"]) / 1000.0
        self.reverse_pull_m = float(gestures["reverse_pull_m"])
        self.reverse_require_idle = bool(gestures.get("reverse_require_idle", True))
        self.reverse_idle_max_pct = float(gestures.get("reverse_idle_max_pct", 5.0))
        self.reverse_mode = str(gestures["reverse_mode"])
        self.reverse_pct = float(gestures["reverse_pct"])
        self.reverse_restore_pct = float(gestures["reverse_restore_pct"])

        control = config["control"]
        boeing_rudder = config["boeing_rudder"]
        airbus = config["airbus"]

        self.control_mode = str(control["mode"])
        self.boeing_rudder_source = str(boeing_rudder["source"])
        self.boeing_rudder_invert = bool(boeing_rudder["invert"])
        self.boeing_rudder_deadzone = float(boeing_rudder["deadzone"])
        self.boeing_rudder_sensitivity = float(boeing_rudder["sensitivity"])
        self.boeing_rudder_smoothing_s = float(boeing_rudder["smoothing_ms"]) / 1000.0

        self.airbus_max_pitch_rad = math.radians(float(airbus["max_pitch_deg"]))
        self.airbus_max_roll_rad = math.radians(float(airbus["max_roll_deg"]))
        self.airbus_deadzone_rad = math.radians(float(airbus["deadzone_deg"]))
        self.airbus_sensitivity = float(airbus["sensitivity"])
        self.airbus_smoothing_s = float(airbus["smoothing_ms"]) / 1000.0
        self.airbus_invert_pitch = bool(airbus["invert_pitch"])
        self.airbus_invert_roll = bool(airbus["invert_roll"])
        self.airbus_auto_center = bool(airbus["auto_center"])
        self.airbus_return_s = float(airbus["return_ms"]) / 1000.0
        self.airbus_rotation_frame = str(airbus["rotation_frame"])
        self.airbus_rudder_enabled = bool(airbus["rudder_enabled"])
        self.airbus_rudder_travel_m = float(airbus["rudder_travel_m"])
        self.airbus_rudder_deadzone_m = float(airbus["rudder_deadzone_m"])
        self.airbus_rudder_sensitivity = float(airbus["rudder_sensitivity"])
        self.airbus_rudder_smoothing_s = float(airbus["rudder_smoothing_ms"]) / 1000.0
        self.airbus_rudder_invert = bool(airbus["rudder_invert"])
        self.airbus_rudder_auto_center = bool(airbus["rudder_auto_center"])
        self.airbus_rudder_return_s = float(airbus["rudder_return_ms"]) / 1000.0
        self.airbus_rudder_ignore_rotation = bool(airbus["rudder_ignore_rotation"])
        self.airbus_rudder_rotation_threshold_dps = float(
            airbus["rudder_rotation_threshold_dps"]
        )
        self.airbus_rudder_rotation_hold_s = float(
            airbus["rudder_rotation_hold_ms"]
        ) / 1000.0
        self.airbus_rudder_rotation_slip_m = float(
            airbus["rudder_rotation_slip_m"]
        )
        self.airbus_rudder_pivot_offset_m = (
            float(airbus["rudder_pivot_x_m"]),
            float(airbus["rudder_pivot_y_m"]),
            float(airbus["rudder_pivot_z_m"]),
        )

        self._right = self._forward_axes(self.forward_yaw_rad)
        self._forward = self._forward_axes(self.forward_yaw_rad, right=False)

        self._last_update: Optional[float] = None

        # Yoke state
        self._aileron = 0.0
        self._elevator = 0.0
        self._left_grab = False
        self._yoke_origin: Optional[Tuple[float, float, float]] = None
        self._yoke_base_aileron = 0.0
        self._yoke_base_elevator = 0.0
        self._center_active = False
        self._center_start_time = 0.0
        self._center_start_aileron = 0.0
        self._center_start_elevator = 0.0

        # Rudder / Airbus state
        self._rudder = 0.0
        self._rudder_center_active = False
        self._rudder_center_start_time = 0.0
        self._rudder_center_start = 0.0
        self._airbus_active = False
        self._airbus_origin_position: Optional[Tuple[float, float, float]] = None
        self._airbus_origin_orientation: Optional[Tuple[float, float, float, float]] = None
        self._airbus_base_aileron = 0.0
        self._airbus_base_elevator = 0.0
        self._airbus_base_rudder = 0.0
        self._airbus_input_logged = False
        self._airbus_last_orientation: Optional[Tuple[float, float, float, float]] = None
        self._airbus_last_orientation_time: Optional[float] = None
        self._airbus_rudder_suppress_until = 0.0
        self._airbus_rudder_rotation_active = False
        self._last_yoke_trace = 0.0
        self._last_airbus_trace = 0.0

        # Throttle state
        self._throttle_pct = 0.0
        self._right_grab = False
        self._throttle_origin: Optional[Tuple[float, float, float]] = None
        self._throttle_base_pct = 0.0
        self._throttle_has_moved = False
        self._throttle_readback_at: Optional[float] = None
        self._throttle_readback_value = 0.0

        # Trigger gesture state
        self._trigger_down = False
        self._trigger_press_time = 0.0
        self._trigger_press_pos: Optional[Tuple[float, float, float]] = None
        self._trigger_suppress_click = False
        self._click_count = 0
        self._last_click_release = 0.0
        self._reverse_active = False
        self._reverse_idle_checked = False
        self._reverse_idle_ok = False

        # Telemetry (persistent until the next action)
        self._last_action = ""
        self._last_event = ""

    # ------------------------------------------------------------------
    # coordinate helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _forward_axes(yaw_rad: float, right: bool = True) -> Tuple[float, float, float]:
        # OpenVR standing space: +X right, +Y up, -Z visual forward.
        sin_y = math.sin(yaw_rad)
        cos_y = math.cos(yaw_rad)
        if right:
            return (cos_y, 0.0, -sin_y)
        return (-sin_y, 0.0, -cos_y)

    def _airbus_rudder_position(
        self, controller: ControllerInput
    ) -> Optional[Tuple[float, float, float]]:
        """Position of the hand rotation centre in room/standing space.

        The OpenVR pose origin of a Pico controller is offset from the hand
        centre by a fixed vector in the controller's local frame.  Adding
        R(q) * offset cancels the translation caused by rotating the wrist
        around the hand, so pure wrist rotation does not drive Rudder while
        intentional arm translation still does.
        """
        if controller.position is None or controller.orientation is None:
            return None
        rotated = quat_rotate(controller.orientation, self.airbus_rudder_pivot_offset_m)
        return (
            controller.position[0] + rotated[0],
            controller.position[1] + rotated[1],
            controller.position[2] + rotated[2],
        )

    def _horizontal_delta(self, controller: ControllerInput,
                          origin: Tuple[float, float, float]) -> Optional[Tuple[float, float, float]]:
        if not controller.active or controller.position is None:
            return None
        return (
            controller.position[0] - origin[0],
            0.0,
            controller.position[2] - origin[2],
        )

    @staticmethod
    def _smooth(current: float, target: float, dt: float, tau_s: float) -> float:
        if tau_s <= 0.0 or dt <= 0.0:
            return target
        alpha = 1.0 - math.exp(-dt / tau_s)
        return current + (target - current) * alpha

    # ------------------------------------------------------------------
    # lifecycle helpers
    # ------------------------------------------------------------------
    def reset(self) -> None:
        """Reset state without sending anything to the simulator."""
        self._aileron = 0.0
        self._elevator = 0.0
        self._rudder = 0.0
        self._left_grab = False
        self._yoke_origin = None
        self._center_active = False
        self._airbus_active = False
        self._airbus_origin_position = None
        self._airbus_origin_orientation = None
        self._airbus_input_logged = False
        self._airbus_last_orientation = None
        self._airbus_last_orientation_time = None
        self._airbus_rudder_suppress_until = 0.0
        self._airbus_rudder_rotation_active = False
        self._last_yoke_trace = 0.0
        self._last_airbus_trace = 0.0
        self._rudder_center_active = False
        self._throttle_pct = 0.0
        self._right_grab = False
        self._throttle_origin = None
        self._throttle_has_moved = False
        self._throttle_readback_at = None
        self._trigger_down = False
        self._trigger_press_pos = None
        self._trigger_suppress_click = False
        self._click_count = 0
        self._last_click_release = 0.0
        self._reverse_active = False
        self._reverse_idle_checked = False
        self._reverse_idle_ok = False
        self._last_action = ""
        self._last_event = ""
        self._last_update = None

    def release_all(self) -> None:
        """Release grabs and center the yoke, e.g. when stopping the adapter."""
        if self._reverse_active:
            self._stop_reverse()
        self._throttle_readback_at = None
        if self._right_grab:
            self._right_grab = False
            if self._throttle_has_moved:
                self._send_throttle(self._throttle_pct)
        yoke_owned = (
            self._left_grab or self._center_active or self._airbus_active
            or self._aileron != 0.0 or self._elevator != 0.0
            or self.control_mode == "airbus"
        )
        rudder_owned = (
            (self.control_mode == "airbus" and self.airbus_rudder_enabled)
            or (self.control_mode == "boeing" and self.boeing_rudder_source != "off")
        )
        self._left_grab = False
        self._center_active = False
        self._airbus_active = False
        self._airbus_origin_position = None
        self._airbus_origin_orientation = None
        self._airbus_last_orientation = None
        self._airbus_last_orientation_time = None
        self._airbus_rudder_suppress_until = 0.0
        self._airbus_rudder_rotation_active = False
        self._rudder_center_active = False
        self._aileron = 0.0
        self._elevator = 0.0
        self._rudder = 0.0
        if yoke_owned:
            self._send_yoke()
        if rudder_owned:
            self._send_rudder()
        self._trigger_down = False
        self._trigger_press_pos = None
        self._trigger_suppress_click = False
        self._click_count = 0
        self._reverse_idle_checked = False
        self._reverse_idle_ok = False
        self._last_update = None

    # ------------------------------------------------------------------
    # main tick
    # ------------------------------------------------------------------
    def update(self, left: ControllerInput, right: ControllerInput,
               now: Optional[float] = None) -> MappingTelemetry:
        if now is None:
            now = time.monotonic()
        if self._last_update is None:
            dt = 0.0
        else:
            dt = max(0.0, min(0.25, now - self._last_update))
        self._last_update = now

        if self.control_mode == "airbus":
            self._update_airbus(left, now, dt)
        else:
            self._update_yoke(left, now, dt)
            self._update_boeing_rudder(left, right, dt)
        self._update_throttle(right, now, dt)
        self._update_gestures(right, now)
        self._maybe_readback_throttle(now)

        click_window_ms = 0
        if self._click_count > 0 and not self._trigger_down:
            remain = self.multi_click_window_s - (now - self._last_click_release)
            click_window_ms = max(0, int(remain * 1000.0))
        return MappingTelemetry(
            aileron=self._aileron,
            elevator=self._elevator,
            rudder=self._rudder,
            throttle_pct=self._throttle_pct,
            left_grab=self._left_grab or self._airbus_active,
            right_grab=self._right_grab,
            reverse_active=self._reverse_active,
            trigger_down=self._trigger_down,
            click_count=self._click_count,
            click_window_ms=click_window_ms,
            last_action=self._last_action,
            last_event=self._last_event,
        )

    # ------------------------------------------------------------------
    # yoke
    # ------------------------------------------------------------------
    def _button_pressed(self, controller: ControllerInput, name: str) -> bool:
        if name == "trigger":
            return bool(controller.trigger)
        return bool(controller.grip)

    def _send_yoke(self) -> None:
        if self.sim is None:
            return
        self.sim.set_aileron(self._aileron)
        self.sim.set_elevator(self._elevator)

    def _send_rudder(self) -> None:
        if self.sim is not None:
            self.sim.set_rudder(self._rudder)

    def _start_yoke(self, left: ControllerInput, now: float) -> None:
        if left.position is None:
            return
        if self._center_active:
            self._center_active = False
        self._left_grab = True
        self._yoke_origin = left.position
        # Start from the current commanded deflection so grabbing never makes
        # the controls jump to neutral.
        self._yoke_base_aileron = self._aileron
        self._yoke_base_elevator = self._elevator

    def _end_yoke(self, now: float) -> None:
        was_active = self._left_grab
        self._left_grab = False
        self._yoke_origin = None
        if was_active and self.yoke_auto_center:
            self._center_active = True
            self._center_start_time = now
            self._center_start_aileron = self._aileron
            self._center_start_elevator = self._elevator

    def _update_yoke(self, left: ControllerInput, now: float, dt: float) -> None:
        if not self.yoke_enabled:
            if self._left_grab:
                self._end_yoke(now)
            # An auto-center already in progress is allowed to finish.
        pressed = self._button_pressed(left, self.yoke_grab_button)

        if self._left_grab:
            if not left.active or not pressed or not self.yoke_enabled:
                self._end_yoke(now)
            else:
                self._update_yoke_target(left, dt)
                return

        if self._center_active:
            self._update_yoke_center(now)
            return

        if self.yoke_enabled and pressed and left.active and not self._left_grab:
            self._start_yoke(left, now)
            self._update_yoke_target(left, dt)

    def _update_yoke_target(self, left: ControllerInput, dt: float) -> None:
        if self._yoke_origin is None or left.position is None:
            return
        delta = (
            left.position[0] - self._yoke_origin[0],
            0.0,
            left.position[2] - self._yoke_origin[2],
        )
        if self.yoke_roll_axis == "vertical":
            # Left-semicircle abstraction: up = full right roll, down =
            # full left roll.  The horizontal component is ignored.
            roll_m = left.position[1] - self._yoke_origin[1]
        else:
            roll_m = _dot(delta, self._right)
        back_m = -_dot(delta, self._forward)

        if abs(roll_m) < self.yoke_deadzone_m:
            roll_m = 0.0
        if abs(back_m) < self.yoke_deadzone_m:
            back_m = 0.0

        roll_frac = roll_m / self.yoke_roll_travel_m * self.yoke_sensitivity
        pitch_frac = back_m / self.yoke_travel_m * self.yoke_sensitivity
        if self.yoke_invert_roll:
            roll_frac = -roll_frac
        if self.yoke_invert_pitch:
            pitch_frac = -pitch_frac

        target_a = _clamp(self._yoke_base_aileron + roll_frac, -1.0, 1.0)
        target_e = _clamp(self._yoke_base_elevator + pitch_frac, -1.0, 1.0)
        self._aileron = _clamp(
            self._smooth(self._aileron, target_a, dt, self.yoke_smoothing_s), -1.0, 1.0
        )
        self._elevator = _clamp(
            self._smooth(self._elevator, target_e, dt, self.yoke_smoothing_s), -1.0, 1.0
        )
        self._send_yoke()
        if (self._last_update is not None
                and self._last_update - self._last_yoke_trace >= 0.1):
            self._last_yoke_trace = self._last_update
            self.log.debug(
                "Yoke raw: pos=(%.3f, %.3f, %.3f) origin=(%.3f, %.3f, %.3f) "
                "roll_m=%.3f back_m=%.3f target=(%.3f, %.3f) out=(%.3f, %.3f) "
                "active=%s grip=%s pose=%s",
                left.position[0], left.position[1], left.position[2],
                self._yoke_origin[0], self._yoke_origin[1], self._yoke_origin[2],
                roll_m, back_m, target_a, target_e, self._aileron, self._elevator,
                left.active, left.grip, left.pose_valid,
            )

    def _update_yoke_center(self, now: float) -> None:
        if self.yoke_return_s <= 0.0:
            frac = 1.0
        else:
            frac = _clamp((now - self._center_start_time) / self.yoke_return_s, 0.0, 1.0)
        self._aileron = self._center_start_aileron * (1.0 - frac)
        self._elevator = self._center_start_elevator * (1.0 - frac)
        if frac >= 1.0:
            self._aileron = 0.0
            self._elevator = 0.0
            self._center_active = False
        self._send_yoke()

    # ------------------------------------------------------------------
    # Rudder and the two control modes
    # ------------------------------------------------------------------
    def _update_boeing_rudder(self, left: ControllerInput,
                              right: ControllerInput, dt: float) -> None:
        source = self.boeing_rudder_source
        if source == "off":
            return
        if source.startswith("left_"):
            controller, axis = left, source[len("left_"):]
        else:
            controller, axis = right, source[len("right_"):]
        if not controller.active:
            raw = 0.0
        elif axis == "stick_x":
            raw = float(controller.stick_x)
        else:
            raw = float(controller.stick_y)

        if abs(raw) <= self.boeing_rudder_deadzone:
            raw = 0.0
        else:
            magnitude = (abs(raw) - self.boeing_rudder_deadzone) / (
                1.0 - self.boeing_rudder_deadzone
            )
            raw = math.copysign(magnitude, raw)
        raw = _clamp(raw * self.boeing_rudder_sensitivity, -1.0, 1.0)
        if self.boeing_rudder_invert:
            raw = -raw
        self._rudder = _clamp(
            self._smooth(self._rudder, raw, dt, self.boeing_rudder_smoothing_s),
            -1.0, 1.0,
        )
        self._send_rudder()

    def _update_airbus(self, left: ControllerInput, now: float, dt: float) -> None:
        pressed = self._button_pressed(left, self.yoke_grab_button)
        if self._airbus_active:
            if not self.yoke_enabled or not pressed or not left.active:
                self._end_airbus(now)
            else:
                self._update_airbus_target(left, now, dt)
                return

        if self._center_active or self._rudder_center_active:
            self._update_airbus_center(now)
            return

        if (self.yoke_enabled and pressed and left.active
                and left.orientation is not None and left.position is not None):
            self._start_airbus(left, now)
            self._update_airbus_target(left, now, dt)

    def _start_airbus(self, left: ControllerInput, now: float) -> None:
        if left.position is None or left.orientation is None:
            return
        self._center_active = False
        self._rudder_center_active = False
        self._airbus_active = True
        self._airbus_origin_position = (
            self._airbus_rudder_position(left) or left.position
        )
        self._airbus_origin_orientation = left.orientation
        self._airbus_base_aileron = self._aileron
        self._airbus_base_elevator = self._elevator
        self._airbus_base_rudder = self._rudder
        self._airbus_input_logged = False
        self._airbus_last_orientation = left.orientation
        self._airbus_last_orientation_time = now
        self._airbus_rudder_suppress_until = 0.0
        self._airbus_rudder_rotation_active = False
        self.log.debug("Airbus sidestick 抓取")

    def _end_airbus(self, now: float) -> None:
        if not self._airbus_active:
            return
        self._airbus_active = False
        self._airbus_origin_position = None
        self._airbus_origin_orientation = None
        self._airbus_last_orientation = None
        self._airbus_last_orientation_time = None
        self._airbus_rudder_suppress_until = 0.0
        self._airbus_rudder_rotation_active = False
        if self.airbus_auto_center:
            self._center_active = True
            self._center_start_time = now
            self._center_start_aileron = self._aileron
            self._center_start_elevator = self._elevator
        if self.airbus_rudder_enabled and self.airbus_rudder_auto_center:
            self._rudder_center_active = True
            self._rudder_center_start_time = now
            self._rudder_center_start = self._rudder
        self.log.debug("Airbus sidestick 松开")

    def _update_airbus_target(self, left: ControllerInput, now: float,
                              dt: float) -> None:
        if (self._airbus_origin_position is None
                or self._airbus_origin_orientation is None
                or left.position is None or left.orientation is None):
            return
        q0 = self._airbus_origin_orientation
        q = left.orientation

        # --- detect rotation about the controller's own centre ---------
        speed_dps = 0.0
        if (self._airbus_last_orientation is not None
                and self._airbus_last_orientation_time is not None):
            elapsed = now - self._airbus_last_orientation_time
            if elapsed > 1e-4:
                q_prev = self._airbus_last_orientation
                dot = abs(
                    q_prev[0] * q[0] + q_prev[1] * q[1]
                    + q_prev[2] * q[2] + q_prev[3] * q[3]
                )
                angle = 2.0 * math.acos(_clamp(dot, 0.0, 1.0))
                speed_dps = math.degrees(angle) / elapsed
                if speed_dps >= self.airbus_rudder_rotation_threshold_dps:
                    self._airbus_rudder_suppress_until = (
                        now + self.airbus_rudder_rotation_hold_s
                    )
        self._airbus_last_orientation = q
        self._airbus_last_orientation_time = now
        suppress_rudder = bool(
            self.airbus_rudder_ignore_rotation
            and now < self._airbus_rudder_suppress_until
        )
        rudder_position = self._airbus_rudder_position(left)
        if rudder_position is None:
            return
        if suppress_rudder and not self._airbus_rudder_rotation_active:
            # Rotation started.  Re-anchor once so the Rudder value does not
            # jump; afterwards small drift is ignored by the slip deadband,
            # while larger intentional translations still reach Rudder.
            self._airbus_origin_position = rudder_position
            self._airbus_base_rudder = self._rudder
            self._airbus_rudder_rotation_active = True
        elif not suppress_rudder and self._airbus_rudder_rotation_active:
            # Rotation stopped (after the hold time).  Make the current
            # Rudder value the new baseline, then accept normal translation.
            self._airbus_origin_position = rudder_position
            self._airbus_base_rudder = self._rudder
            self._airbus_rudder_rotation_active = False

        # --- roll / pitch from rotation delta --------------------------
        if self.airbus_rotation_frame == "world":
            # SaccFlight/VAU320 style: rotation delta in the pilot frame.
            delta_q = quat_mul(q, quat_conjugate(q0))
            up = quat_rotate(delta_q, (0.0, 1.0, 0.0))
            backward = (-self._forward[0], 0.0, -self._forward[2])
            roll_comp = _dot(up, self._right)
            pitch_comp = _dot(up, backward)
        else:
            # Rotation relative to the controller's initial grip frame.
            delta_q = quat_mul(quat_conjugate(q0), q)
            up = quat_rotate(delta_q, (0.0, 1.0, 0.0))
            roll_comp = up[0]
            pitch_comp = up[2]
        pitch_rad = math.asin(_clamp(pitch_comp, -1.0, 1.0))
        roll_rad = math.asin(_clamp(roll_comp, -1.0, 1.0))

        if abs(pitch_rad) < self.airbus_deadzone_rad:
            pitch_in = 0.0
        else:
            pitch_in = pitch_rad / self.airbus_max_pitch_rad * self.airbus_sensitivity
        if abs(roll_rad) < self.airbus_deadzone_rad:
            roll_in = 0.0
        else:
            roll_in = roll_rad / self.airbus_max_roll_rad * self.airbus_sensitivity
        pitch_in = _clamp(pitch_in, -1.0, 1.0)
        roll_in = _clamp(roll_in, -1.0, 1.0)
        if self.airbus_invert_pitch:
            pitch_in = -pitch_in
        if self.airbus_invert_roll:
            roll_in = -roll_in

        # --- rudder from lateral translation ---------------------------
        delta = (
            rudder_position[0] - self._airbus_origin_position[0],
            0.0,
            rudder_position[2] - self._airbus_origin_position[2],
        )
        lateral_m = _dot(delta, self._right)
        if suppress_rudder:
            # Ignore wrist-rotation drift up to the configured slip, but do
            # not swallow a deliberate lateral translation indefinitely.
            if abs(lateral_m) <= self.airbus_rudder_rotation_slip_m:
                lateral_m = 0.0
            else:
                lateral_m = math.copysign(
                    abs(lateral_m) - self.airbus_rudder_rotation_slip_m,
                    lateral_m,
                )
        if abs(lateral_m) < self.airbus_rudder_deadzone_m:
            lateral_m = 0.0
        rudder_in = 0.0
        if self.airbus_rudder_enabled:
            rudder_in = lateral_m / self.airbus_rudder_travel_m * self.airbus_rudder_sensitivity
            rudder_in = _clamp(rudder_in, -1.0, 1.0)
            if self.airbus_rudder_invert:
                rudder_in = -rudder_in

        target_a = _clamp(self._airbus_base_aileron + roll_in, -1.0, 1.0)
        target_e = _clamp(self._airbus_base_elevator + pitch_in, -1.0, 1.0)
        target_r = _clamp(self._airbus_base_rudder + rudder_in, -1.0, 1.0)
        self._aileron = _clamp(
            self._smooth(self._aileron, target_a, dt, self.airbus_smoothing_s),
            -1.0, 1.0,
        )
        self._elevator = _clamp(
            self._smooth(self._elevator, target_e, dt, self.airbus_smoothing_s),
            -1.0, 1.0,
        )
        if self.airbus_rudder_enabled:
            self._rudder = _clamp(
                self._smooth(self._rudder, target_r, dt, self.airbus_rudder_smoothing_s),
                -1.0, 1.0,
            )
        if (not self._airbus_input_logged
                and (abs(pitch_in) > 0.0 or abs(roll_in) > 0.0 or abs(rudder_in) > 0.0)):
            self._airbus_input_logged = True
            self.log.debug(
                "Airbus 输入: frame=%s pitch=%.1f° roll=%.1f° lateral=%.3f m "
                "speed=%.1f°/s suppress_rudder=%s -> elevator=%.2f aileron=%.2f rudder=%.2f",
                self.airbus_rotation_frame, math.degrees(pitch_rad),
                math.degrees(roll_rad), lateral_m, speed_dps, suppress_rudder,
                self._elevator, self._aileron, self._rudder,
            )
        if now - self._last_airbus_trace >= 0.1:
            self._last_airbus_trace = now
            self.log.debug(
                "Airbus raw[%s]: pos=(%.3f, %.3f, %.3f) pivot_pos=(%.3f, %.3f, %.3f) "
                "origin=(%.3f, %.3f, %.3f) "
                "q0=(%.3f, %.3f, %.3f, %.3f) q=(%.3f, %.3f, %.3f, %.3f) "
                "roll_input=%.3f pitch_input=%.3f lateral=%.3f speed=%.1f°/s "
                "suppress_rudder=%s out=(%.3f, %.3f, %.3f) active=%s grip=%s",
                self.airbus_rotation_frame,
                left.position[0], left.position[1], left.position[2],
                rudder_position[0], rudder_position[1], rudder_position[2],
                self._airbus_origin_position[0], self._airbus_origin_position[1],
                self._airbus_origin_position[2],
                q0[0], q0[1], q0[2], q0[3], q[0], q[1], q[2], q[3],
                roll_in, pitch_in, lateral_m, speed_dps, suppress_rudder,
                self._aileron, self._elevator, self._rudder,
                left.active, left.grip,
            )
        self._send_yoke()
        if self.airbus_rudder_enabled:
            self._send_rudder()

    def _update_airbus_center(self, now: float) -> None:
        changed = False
        if self._center_active:
            if self.airbus_return_s <= 0.0:
                frac = 1.0
            else:
                frac = _clamp((now - self._center_start_time) / self.airbus_return_s,
                              0.0, 1.0)
            self._aileron = self._center_start_aileron * (1.0 - frac)
            self._elevator = self._center_start_elevator * (1.0 - frac)
            if frac >= 1.0:
                self._aileron = 0.0
                self._elevator = 0.0
                self._center_active = False
            changed = True
        if self._rudder_center_active:
            if self.airbus_rudder_return_s <= 0.0:
                rfrac = 1.0
            else:
                rfrac = _clamp(
                    (now - self._rudder_center_start_time) / self.airbus_rudder_return_s,
                    0.0, 1.0,
                )
            self._rudder = self._rudder_center_start * (1.0 - rfrac)
            if rfrac >= 1.0:
                self._rudder = 0.0
                self._rudder_center_active = False
            changed = True
        if changed:
            self._send_yoke()
            if self.airbus_rudder_enabled:
                self._send_rudder()

    # ------------------------------------------------------------------
    # throttle
    # ------------------------------------------------------------------
    def _send_throttle(self, percent: float) -> None:
        if self.sim is not None:
            self.sim.set_throttle_pct(percent)

    def _read_throttle_for_grab(self) -> float:
        current = self._throttle_pct
        if self.throttle_read_sim and self.sim is not None:
            try:
                value = self.sim.read_throttle_pct()
            except Exception:
                self.log.exception("读取模拟器油门位置失败")
                value = None
            if value is not None:
                current = float(value)
                self.log.debug("抓取油门时从模拟器读取到 %.2f%%", current)
            else:
                self.log.debug("无法从模拟器读取油门，使用上次值 %.2f%%", current)
        return _clamp(current, 0.0, 100.0)

    def _start_throttle(self, right: ControllerInput) -> None:
        if right.position is None:
            return
        self._throttle_base_pct = self._read_throttle_for_grab()
        self._throttle_pct = self._throttle_base_pct
        self._throttle_origin = right.position
        self._right_grab = True
        self._throttle_has_moved = False
        self._throttle_readback_at = None
        self.log.debug("抓取油门：基准 %.2f%%（未移动鼠标前不发送油门命令）",
                       self._throttle_base_pct)
        self._log_autothrottle_state()

    def _log_autothrottle_state(self) -> None:
        if self.sim is None:
            return
        try:
            state = self.sim.read_autothrottle_state()
        except Exception:
            self.log.exception("读取自动油门状态失败")
            return
        if state is not None:
            armed, active = state
            self.log.debug(
                "自动油门状态：armed=%s active=%s（active=True 时手动油门会被 A/T 覆盖）",
                armed, active,
            )

    def _end_throttle(self, now: float) -> None:
        self._right_grab = False
        self._throttle_origin = None
        if not self._throttle_has_moved:
            self.log.debug("松开油门：本次未产生位移，保持原位置")
            return
        self._send_throttle(self._throttle_pct)
        # Verify, at debug level, whether the simulator kept the commanded
        # value after we stopped sending axis events.  This is diagnostic only.
        self._throttle_readback_at = now + 1.5
        self._throttle_readback_value = self._throttle_pct
        self.log.debug("松开油门：保持 %.2f%%", self._throttle_pct)

    def _update_throttle(self, right: ControllerInput, now: float, dt: float) -> None:
        pressed = self._button_pressed(right, self.throttle_grab_button)
        if self._right_grab:
            if not self.throttle_enabled or self._reverse_active or not right.active or not pressed:
                if self._reverse_active:
                    # Reverse owns the throttle; do not send the normal value.
                    self._right_grab = False
                    self._throttle_origin = None
                    self._throttle_has_moved = False
                    self._throttle_readback_at = None
                else:
                    self._end_throttle(now)
                return
            self._update_throttle_target(right, dt)
            return

        if (self.throttle_enabled and not self._reverse_active
                and pressed and right.active):
            self._start_throttle(right)
            self._update_throttle_target(right, dt)

    def _update_throttle_target(self, right: ControllerInput, dt: float) -> None:
        if self._throttle_origin is None or right.position is None:
            return
        delta = (
            right.position[0] - self._throttle_origin[0],
            0.0,
            right.position[2] - self._throttle_origin[2],
        )
        forward_m = _dot(delta, self._forward)
        just_started = False
        if not self._throttle_has_moved:
            if abs(forward_m) < self.throttle_deadzone_m:
                return
            self._throttle_has_moved = True
            just_started = True
        if abs(forward_m) < self.throttle_deadzone_m:
            forward_m = 0.0
        change = forward_m / self.throttle_travel_m * self.throttle_sensitivity * 100.0
        if self.throttle_invert:
            change = -change
        target = _clamp(
            self._throttle_base_pct + change,
            self.throttle_min_pct,
            self.throttle_max_pct,
        )
        self._throttle_pct = _clamp(
            self._smooth(self._throttle_pct, target, dt, self.throttle_smoothing_s),
            -100.0,
            100.0,
        )
        if just_started:
            self.log.debug(
                "油门开始移动：基准 %.2f%%，位移 %.3f m，目标 %.2f%%",
                self._throttle_base_pct, forward_m, self._throttle_pct,
            )
        self._send_throttle(self._throttle_pct)

    def _maybe_readback_throttle(self, now: float) -> None:
        if (self._throttle_readback_at is None or now < self._throttle_readback_at
                or self._right_grab or self._reverse_active):
            return
        self._throttle_readback_at = None
        if self.sim is None:
            return
        try:
            value = self.sim.read_throttle_pct()
        except Exception:
            self.log.exception("油门回读失败")
            return
        if value is not None:
            self.log.debug(
                "油门松开回读：命令 %.2f%%，模拟器当前 %.2f%%",
                self._throttle_readback_value, value,
            )

    # ------------------------------------------------------------------
    # trigger gestures (reverse + multi-click)
    # ------------------------------------------------------------------
    def _update_gestures(self, right: ControllerInput, now: float) -> None:
        if not self.gestures_enabled:
            if self._reverse_active:
                self._stop_reverse()
            self._trigger_down = False
            self._trigger_press_pos = None
            self._trigger_suppress_click = False
            self._click_count = 0
            self._reverse_idle_checked = False
            self._reverse_idle_ok = False
            return

        # A finished click sequence is dispatched once the multi-click window
        # has elapsed and the trigger is not currently held.  A pending count
        # is held while a new press starts inside the window so a triple click
        # can still win over a double click.
        if (not self._trigger_down and self._click_count > 0
                and now - self._last_click_release >= self.multi_click_window_s):
            self._dispatch_clicks()

        available = bool(right.detected)
        pressed = self._button_pressed(right, self.trigger_button) if available else False

        if self._trigger_down and not pressed:
            self._release_trigger(now, suppress=not available, right=right)
        elif not self._trigger_down and pressed and available:
            self._trigger_down = True
            self._trigger_press_time = now
            self._trigger_press_pos = right.position if right.active else None
            self._trigger_suppress_click = False
            self._reverse_idle_checked = False
            self._reverse_idle_ok = False

        if self._trigger_down and pressed:
            self._check_reverse(right, now)

    def _check_reverse(self, right: ControllerInput, now: float) -> None:
        if (not self.reverse_enabled or self._reverse_active
                or self._trigger_press_pos is None or not right.active):
            return
        duration = now - self._trigger_press_time
        if duration < self.reverse_long_press_s:
            return
        delta = (
            right.position[0] - self._trigger_press_pos[0],
            0.0,
            right.position[2] - self._trigger_press_pos[2],
        )
        back_m = -_dot(delta, self._forward)
        if back_m < self.reverse_pull_m:
            return

        # VAU320-style reverser interlock: the reverser can only be selected
        # while the thrust levers are at idle.  This prevents the reverse
        # gesture from firing while takeoff/climb thrust is set.
        if self.reverse_require_idle and not self._reverse_idle_checked:
            current: Optional[float] = None
            if self.sim is not None:
                try:
                    current = self.sim.read_throttle_pct()
                except Exception:
                    self.log.exception("Reverse 怠速检查：读取油门失败")
            if current is None:
                current = self._throttle_pct
            self._reverse_idle_ok = current is not None and current <= self.reverse_idle_max_pct
            self._reverse_idle_checked = True
            self.log.debug(
                "Reverse 怠速检查：当前油门 %.2f%%，怠速上限 %.2f%%，允许=%s",
                current if current is not None else float("nan"),
                self.reverse_idle_max_pct, self._reverse_idle_ok,
            )
        if self.reverse_require_idle and not self._reverse_idle_ok:
            self._log_autothrottle_state()
            return

        self._start_reverse()
        self._trigger_suppress_click = True
        self._click_count = 0

    def _release_trigger(self, now: float, suppress: bool,
                         right: ControllerInput | None = None) -> None:
        duration = now - self._trigger_press_time if self._trigger_down else 0.0
        if self._reverse_active:
            self._stop_reverse()
            suppress = True
        self._trigger_down = False
        self._trigger_press_pos = None
        self._reverse_idle_checked = False
        self._reverse_idle_ok = False

        if suppress or duration > self.click_max_press_s:
            self._click_count = 0
            return

        if (self._click_count > 0
                and now - self._last_click_release <= self.multi_click_window_s):
            self._click_count += 1
        else:
            self._click_count = 1
        self._last_click_release = now

    def _dispatch_clicks(self) -> None:
        count = self._click_count
        self._click_count = 0
        if count == 2:
            self._do_action(self.double_action)
        elif count == 3:
            self._do_action(self.triple_action)
        # A single click does nothing; more than three clicks are discarded.

    def _do_action(self, action: str) -> None:
        if action == "TOGA":
            if self.sim is not None:
                self.sim.trigger_toga()
            self._last_action = "TOGA"
            self._last_event = "TOGA"
            self.log.info("触发 TOGA")
        elif action == "AT_DISCONNECT":
            if self.sim is not None:
                self.sim.trigger_at_disconnect()
            self._last_action = "AT_DISCONNECT"
            self._last_event = "AT_DISCONNECT"
            self.log.info("触发 A/T 断开")
        else:
            self._last_action = "NONE"

    def _start_reverse(self) -> None:
        if self._reverse_active:
            return
        self._reverse_active = True
        self._throttle_readback_at = None
        if self._right_grab:
            self._right_grab = False
            self._throttle_origin = None
            self._throttle_has_moved = False

        if self.reverse_mode == "event":
            if self.sim is not None:
                self.sim.trigger_reverse_start()
            self._throttle_pct = self.reverse_pct
            event = "REVERSE_EVENT"
        else:
            self._throttle_pct = self.reverse_pct
            self._send_throttle(self._throttle_pct)
            event = "REVERSE_AXIS"
        self._last_action = "REVERSE_ON"
        self._last_event = event
        self.log.info("进入 Reverse（%s，设定 %.1f%%）", event, self.reverse_pct)

    def _stop_reverse(self) -> None:
        if not self._reverse_active:
            return
        if self.reverse_mode == "event":
            if self.sim is not None:
                self.sim.trigger_reverse_stop()
        self._throttle_pct = self.reverse_restore_pct
        self._send_throttle(self._throttle_pct)
        self._reverse_active = False
        self._last_action = "REVERSE_OFF"
        self._last_event = "REVERSE_STOP"
        self.log.info("退出 Reverse，恢复油门 %.1f%%", self.reverse_restore_pct)
