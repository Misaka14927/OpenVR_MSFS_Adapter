"""Small, UI-friendly data models shared by the reader, engine and GUI."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Tuple


@dataclass
class ControllerInput:
    """Snapshot of one tracked controller for one polling tick.

    ``position`` is in SteamVR standing tracking space (metres):
    +X right, +Y up, -Z forward.  It is ``None`` when the pose is not valid.
    """

    side: str
    index: int = -1
    serial: str = ""
    model: str = ""
    controller_type: str = ""
    detected: bool = False
    connected: bool = False
    pose_valid: bool = False
    tracking_result: int = 0
    trigger: bool = False
    grip: bool = False
    trigger_axis: float = 0.0
    grip_axis: float = 0.0
    position: Tuple[float, float, float] | None = None
    # Device-local-to-tracking-space orientation as (w, x, y, z).
    orientation: Tuple[float, float, float, float] | None = None
    # Legacy OpenVR Axis0: the thumbstick (X right, Y up).
    stick_x: float = 0.0
    stick_y: float = 0.0
    buttons: int = 0
    axes: Tuple[Tuple[float, float], ...] = field(default_factory=tuple)

    @property
    def active(self) -> bool:
        return bool(self.detected and self.pose_valid and self.position is not None)


@dataclass
class AdapterStatus:
    """Thread-safe snapshot published by the engine and polled by the GUI."""

    running: bool = False
    ovr_connected: bool = False
    sim_connected: bool = False
    left: ControllerInput = field(default_factory=lambda: ControllerInput("left"))
    right: ControllerInput = field(default_factory=lambda: ControllerInput("right"))

    yoke_aileron: float = 0.0       # normalised -1..+1
    yoke_elevator: float = 0.0      # normalised -1..+1 (positive = nose up)
    rudder: float = 0.0             # normalised -1..+1, positive = right rudder
    throttle_pct: float = 0.0       # percent, may be negative during reverse

    left_grab: bool = False
    right_grab: bool = False
    reverse_active: bool = False
    trigger_down: bool = False
    click_count: int = 0            # completed clicks waiting for the multi-click window
    click_window_ms: int = 0

    autothrottle_armed: bool | None = None
    autothrottle_active: bool | None = None

    last_action: str = ""
    last_event: str = ""
    last_error: str = ""
    ovr_error: str = ""
    sim_error: str = ""
    updated_monotonic: float = 0.0
