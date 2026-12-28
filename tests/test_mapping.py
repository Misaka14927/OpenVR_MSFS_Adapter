import copy
import unittest
from dataclasses import replace

from ovrmsfs.config import default_config
from ovrmsfs.mapping import MappingEngine
from ovrmsfs.models import ControllerInput
from ovrmsfs.quat import quat_mul, quat_rotate


class FakeSim:
    def __init__(self, throttle=50.0):
        self.aileron = []
        self.elevator = []
        self.rudder = []
        self.throttle = []
        self.actions = []
        self.throttle_value = throttle

    def set_aileron(self, value):
        self.aileron.append(value)

    def set_elevator(self, value):
        self.elevator.append(value)

    def set_rudder(self, value):
        self.rudder.append(value)

    def set_throttle_pct(self, percent):
        self.throttle.append(percent)

    def read_throttle_pct(self):
        return self.throttle_value

    def read_autothrottle_state(self):
        return (False, False)

    def trigger_toga(self):
        self.actions.append("TOGA")

    def trigger_at_disconnect(self):
        self.actions.append("AT_DISCONNECT")

    def trigger_reverse_start(self):
        self.actions.append("REVERSE_START")

    def trigger_reverse_stop(self):
        self.actions.append("REVERSE_STOP")


def controller(side="left", pos=(0.0, 0.0, 0.0), grip=False, trigger=False,
               active=True, orientation=None, stick_x=0.0, stick_y=0.0):
    return ControllerInput(
        side=side, index=1 if side == "left" else 2,
        serial=f"PICO_CONTROLLER_{side.upper()}", model="Pico Phoenix",
        controller_type="pico_controller", detected=active, connected=active,
        pose_valid=active, trigger=trigger, grip=grip,
        position=pos if active else None,
        orientation=orientation if active else None,
        stick_x=stick_x, stick_y=stick_y,
    )


def make_engine(sim=None, **overrides):
    cfg = default_config()
    cfg["yoke"]["smoothing_ms"] = 0
    cfg["yoke"]["auto_center"] = True
    cfg["yoke"]["invert_roll"] = False
    cfg["yoke"]["invert_pitch"] = False
    cfg["throttle"]["smoothing_ms"] = 0
    cfg["gestures"]["click_max_press_ms"] = 120
    cfg["gestures"]["multi_click_window_ms"] = 200
    cfg["gestures"]["reverse_pull_m"] = 0.10
    for dotted, value in overrides.items():
        section, key = dotted.split(".", 1)
        cfg[section][key] = value
    sim = sim or FakeSim()
    engine = MappingEngine(cfg, sim, logger=None)
    return engine, sim, cfg


class MappingTests(unittest.TestCase):
    def tick(self, engine, left, right, now):
        return engine.update(left, right, now)

    def test_yoke_roll_pitch_and_auto_center(self):
        engine, sim, _ = make_engine()
        left = controller("left", (0, 0, 0), grip=True)
        tele = self.tick(engine, left, controller("right"), 1.0)
        self.assertTrue(tele.left_grab)
        # Default left-semicircle Yoke: +Y = roll right at the top, +Z = pull
        # back = pitch up.
        left = replace(left, position=(0.0, 0.06, 0.09))
        tele = self.tick(engine, left, controller("right"), 1.1)
        self.assertAlmostEqual(tele.aileron, 0.5, places=2)
        self.assertAlmostEqual(tele.elevator, 0.5, places=2)
        self.assertTrue(sim.aileron or sim.elevator)
        # Release -> auto-center.
        tele = self.tick(engine, replace(left, grip=False, position=None),
                         controller("right"), 1.2)
        self.assertFalse(tele.left_grab)
        tele = self.tick(engine, replace(left, grip=False, position=None),
                         controller("right"), 1.6)
        self.assertAlmostEqual(tele.aileron, 0.0, places=5)
        self.assertAlmostEqual(tele.elevator, 0.0, places=5)

    def test_throttle_relative_and_hold(self):
        engine, sim, _ = make_engine()
        right = controller("right", (0, 0, 0), grip=True)
        # No throttle output until the grab begins.
        self.assertFalse(sim.throttle)
        tele = self.tick(engine, controller("left"), right, 1.0)
        self.assertTrue(tele.right_grab)
        self.assertAlmostEqual(tele.throttle_pct, 50.0)
        # Move forward (-Z) by half travel -> +50% -> clamped at 100.
        right = replace(right, position=(0, 0, -0.09))
        tele = self.tick(engine, controller("left"), right, 1.1)
        self.assertAlmostEqual(tele.throttle_pct, 100.0)
        # Pull back by 0.09m -> 50 - 50 = 0.
        right = replace(right, position=(0, 0, 0.09))
        tele = self.tick(engine, controller("left"), right, 1.2)
        self.assertAlmostEqual(tele.throttle_pct, 0.0)
        # Release holds the last value.
        tele = self.tick(engine, controller("left"),
                         replace(right, grip=False, position=None), 1.3)
        self.assertFalse(tele.right_grab)
        self.assertAlmostEqual(tele.throttle_pct, 0.0)
        self.assertTrue(sim.throttle)

    def test_throttle_grab_without_motion_does_not_send(self):
        engine, sim, _ = make_engine()
        right = controller("right", (0, 0, 0), grip=True)
        tele = self.tick(engine, controller("left"), right, 1.0)
        self.assertTrue(tele.right_grab)
        self.assertAlmostEqual(tele.throttle_pct, 50.0)
        tele = self.tick(engine, controller("left"),
                         replace(right, grip=False, position=None), 1.1)
        self.assertFalse(tele.right_grab)
        self.assertFalse(sim.throttle)

    def test_double_click_toga_and_triple_click_at(self):
        engine, sim, _ = make_engine()
        right = controller("right")
        t = 1.0
        for count in (2, 3):
            sim.actions.clear()
            engine.reset()
            for i in range(count):
                self.tick(engine, controller("left"), replace(right, trigger=True), t)
                t += 0.05
                self.tick(engine, controller("left"), replace(right, trigger=False), t)
                t += 0.05
            # Wait for the multi-click window to elapse.
            t += 0.25
            self.tick(engine, controller("left"), right, t)
            expected = "TOGA" if count == 2 else "AT_DISCONNECT"
            self.assertEqual(sim.actions, [expected], f"count={count}")
            t += 1.0

    def test_long_press_no_pull_is_not_a_click_or_reverse(self):
        engine, sim, _ = make_engine()
        right = controller("right", (0, 0, 0), trigger=True)
        self.tick(engine, controller("left"), right, 1.0)
        self.tick(engine, controller("left"), right, 1.8)  # long, but no pull
        self.assertFalse(engine._reverse_active)
        self.tick(engine, controller("left"), replace(right, trigger=False), 1.9)
        self.tick(engine, controller("left"), controller("right"), 2.2)
        self.assertEqual(sim.actions, [])

    def test_reverse_trigger_pull_and_idle_interlock(self):
        engine, sim, _ = make_engine(sim=FakeSim(throttle=0.0))
        right = controller("right", (0, 0, 0), trigger=True)
        # Holding trigger without pulling back does nothing.
        self.tick(engine, controller("left"), right, 1.0)
        self.assertFalse(engine._reverse_active)
        # Trigger held + pull back at idle: immediate reverse (no long press).
        right = replace(right, position=(0, 0, 0.20))
        tele = self.tick(engine, controller("left"), right, 1.05)
        self.assertTrue(tele.reverse_active)
        self.assertAlmostEqual(tele.throttle_pct, -25.0)
        self.assertTrue(sim.throttle)
        # Release trigger -> reverse off, restore throttle 0%.
        tele = self.tick(engine, controller("left"),
                         replace(right, trigger=False), 1.1)
        self.assertFalse(tele.reverse_active)
        self.assertAlmostEqual(tele.throttle_pct, 0.0)
        self.assertEqual(sim.throttle[-1], 0.0)

    def test_reverse_requires_idle_throttle(self):
        engine, sim, _ = make_engine(sim=FakeSim(throttle=50.0))
        right = controller("right", (0, 0, 0), trigger=True)
        self.tick(engine, controller("left"), right, 1.0)
        tele = self.tick(engine, controller("left"),
                         replace(right, position=(0, 0, 0.20)), 1.1)
        self.assertFalse(tele.reverse_active)
        self.assertFalse(sim.throttle)

    def test_reverse_event_mode(self):
        engine, sim, _ = make_engine(sim=FakeSim(throttle=0.0),
                                     **{"gestures.reverse_mode": "event"})
        right = controller("right", (0, 0, 0), trigger=True)
        self.tick(engine, controller("left"), right, 1.0)
        right = replace(right, position=(0, 0, 0.20))
        tele = self.tick(engine, controller("left"), right, 1.05)
        self.assertTrue(tele.reverse_active)
        self.assertIn("REVERSE_START", sim.actions)
        self.tick(engine, controller("left"), replace(right, trigger=False), 1.1)
        self.assertIn("REVERSE_STOP", sim.actions)

    def test_inversion_flags_negate_yoke(self):
        engine, sim, _ = make_engine(**{"yoke.invert_roll": True,
                                        "yoke.invert_pitch": True})
        left = controller("left", (0, 0, 0), grip=True)
        self.tick(engine, left, controller("right"), 1.0)
        left = replace(left, position=(0.0, 0.06, 0.09))
        tele = self.tick(engine, left, controller("right"), 1.1)
        self.assertAlmostEqual(tele.aileron, -0.5, places=2)
        self.assertAlmostEqual(tele.elevator, -0.5, places=2)

    def test_yoke_horizontal_roll_option(self):
        engine, sim, _ = make_engine(**{"yoke.roll_axis": "horizontal"})
        left = controller("left", (0, 0, 0), grip=True)
        self.tick(engine, left, controller("right"), 1.0)
        left = replace(left, position=(0.09, 0.0, 0.0))
        tele = self.tick(engine, left, controller("right"), 1.1)
        self.assertAlmostEqual(tele.aileron, 0.75, places=2)

    def test_boeing_rudder_uses_selected_stick_axis(self):
        engine, sim, _ = make_engine(
            **{"boeing_rudder.source": "left_stick_x",
               "boeing_rudder.deadzone": 0.0,
               "boeing_rudder.smoothing_ms": 0.0}
        )
        left = controller("left", stick_x=0.5)
        tele = self.tick(engine, left, controller("right"), 1.0)
        self.assertAlmostEqual(tele.rudder, 0.5, places=2)
        self.assertAlmostEqual(sim.rudder[-1], 0.5, places=2)

    def test_boeing_rudder_off_does_not_touch_rudder(self):
        engine, sim, _ = make_engine()
        self.tick(engine, controller("left", stick_x=0.5),
                  controller("right"), 1.0)
        self.assertEqual(sim.rudder, [])

    def test_airbus_sidestick_rotation_controls_roll_pitch(self):
        import math
        pitch_q = (math.cos(math.radians(15)), math.sin(math.radians(15)), 0.0, 0.0)
        roll_q = (math.cos(math.radians(15)), 0.0, 0.0, -math.sin(math.radians(15)))
        engine, sim, _ = make_engine(**{
            "control.mode": "airbus",
            "airbus.smoothing_ms": 0.0,
            "airbus.invert_pitch": False,
            "airbus.invert_roll": False,
            "airbus.deadzone_deg": 0.0,
            "airbus.rudder_smoothing_ms": 0.0,
            "airbus.rudder_deadzone_m": 0.0,
            "airbus.rudder_ignore_rotation": False,
            "airbus.rudder_pivot_x_m": 0.0,
            "airbus.rudder_pivot_y_m": 0.0,
            "airbus.rudder_pivot_z_m": 0.0,
            "airbus.return_ms": 50.0,
            "airbus.rudder_return_ms": 50.0,
        })
        identity = (1.0, 0.0, 0.0, 0.0)
        left = controller("left", (0, 0, 0), grip=True, orientation=identity)
        self.tick(engine, left, controller("right"), 1.0)

        left = replace(left, orientation=pitch_q)
        tele = self.tick(engine, left, controller("right"), 1.1)
        self.assertAlmostEqual(tele.elevator, 1.0, places=2)
        self.assertAlmostEqual(tele.aileron, 0.0, places=2)

        left = replace(left, orientation=roll_q, position=(0.05, 0.0, 0.0))
        tele = self.tick(engine, left, controller("right"), 1.2)
        self.assertAlmostEqual(tele.aileron, 1.0, places=2)
        self.assertAlmostEqual(tele.elevator, 0.0, places=2)
        self.assertAlmostEqual(tele.rudder, 0.5, places=2)
        self.assertAlmostEqual(sim.rudder[-1], 0.5, places=2)

        left = replace(left, grip=False, position=None, orientation=None)
        tele = self.tick(engine, left, controller("right"), 1.3)
        tele = self.tick(engine, left, controller("right"), 1.4)
        self.assertAlmostEqual(tele.aileron, 0.0, places=5)
        self.assertAlmostEqual(tele.elevator, 0.0, places=5)
        self.assertAlmostEqual(tele.rudder, 0.0, places=5)

    def test_airbus_rotation_ignores_lateral_drift_and_uses_world_frame(self):
        import math
        half30 = math.radians(15.0)
        yaw30 = (math.cos(half30), 0.0, math.sin(half30), 0.0)
        world_roll30 = (math.cos(half30), 0.0, 0.0, -math.sin(half30))
        current = quat_mul(world_roll30, yaw30)
        engine, sim, _ = make_engine(**{
            "control.mode": "airbus",
            "airbus.rotation_frame": "world",
            "airbus.invert_pitch": False,
            "airbus.invert_roll": False,
            "airbus.max_roll_deg": 30.0,
            "airbus.deadzone_deg": 0.0,
            "airbus.smoothing_ms": 0.0,
            "airbus.rudder_ignore_rotation": True,
            "airbus.rudder_rotation_threshold_dps": 15.0,
            "airbus.rudder_rotation_hold_ms": 100.0,
            "airbus.rudder_smoothing_ms": 0.0,
            "airbus.rudder_deadzone_m": 0.0,
            "airbus.rudder_rotation_slip_m": 0.02,
            "airbus.rudder_pivot_x_m": 0.0,
            "airbus.rudder_pivot_y_m": 0.0,
            "airbus.rudder_pivot_z_m": 0.0,
        })
        left = controller("left", (0, 0, 0), grip=True, orientation=yaw30)
        self.tick(engine, left, controller("right"), 1.0)
        # Rotate about the world/pilot forward axis with a small lateral
        # drift.  Roll must reflect the rotation, and the sub-slip drift must
        # not leak into Rudder while the controller is rotating.
        left = replace(left, orientation=current, position=(0.01, 0.0, 0.0))
        tele = self.tick(engine, left, controller("right"), 1.01)
        self.assertAlmostEqual(tele.aileron, 1.0, places=2)
        self.assertAlmostEqual(tele.rudder, 0.0, places=3)
        # Rotation stops and the hold window expires: re-anchor.
        left = replace(left, position=(0.03, 0.0, 0.0))
        tele = self.tick(engine, left, controller("right"), 1.20)
        self.assertAlmostEqual(tele.rudder, 0.0, places=3)
        # A fresh lateral translation after rotation starts the rudder again.
        left = replace(left, position=(0.06, 0.0, 0.0))
        tele = self.tick(engine, left, controller("right"), 1.30)
        self.assertAlmostEqual(tele.rudder, 0.3, places=2)

    def test_airbus_rudder_still_works_during_rotation_beyond_slip(self):
        import math
        half30 = math.radians(15.0)
        roll30 = (math.cos(half30), 0.0, 0.0, -math.sin(half30))
        engine, sim, _ = make_engine(**{
            "control.mode": "airbus",
            "airbus.rudder_ignore_rotation": True,
            "airbus.rudder_rotation_threshold_dps": 15.0,
            "airbus.rudder_rotation_hold_ms": 100.0,
            "airbus.rudder_rotation_slip_m": 0.02,
            "airbus.rudder_smoothing_ms": 0.0,
            "airbus.rudder_deadzone_m": 0.0,
            "airbus.rudder_pivot_x_m": 0.0,
            "airbus.rudder_pivot_y_m": 0.0,
            "airbus.rudder_pivot_z_m": 0.0,
        })
        left = controller("left", (0, 0, 0), grip=True,
                          orientation=(1.0, 0.0, 0.0, 0.0))
        self.tick(engine, left, controller("right"), 1.0)
        # Start rotation on a tick; the initial drift is re-anchored.
        left = replace(left, orientation=roll30, position=(0.01, 0.0, 0.0))
        self.tick(engine, left, controller("right"), 1.01)
        # Keep rotating / hold suppression, then intentionally translate
        # beyond the slip deadband: Rudder must respond.
        left = replace(left, orientation=roll30, position=(0.04, 0.0, 0.0))
        tele = self.tick(engine, left, controller("right"), 1.02)
        self.assertAlmostEqual(tele.rudder, 0.1, places=2)

    def test_airbus_rudder_pivot_offset_cancels_rotation_translation(self):
        import math
        offset = (0.0, 0.04, 0.10)
        pivot = offset  # at identity orientation, p=0 -> p_eff = offset
        q_roll = (math.cos(math.radians(15)), 0.0, 0.0,
                  -math.sin(math.radians(15)))
        rotated = quat_rotate(q_roll, offset)
        # Pure rotation about the hand centre: p = pivot - R(q) * offset.
        pos = (pivot[0] - rotated[0], pivot[1] - rotated[1],
               pivot[2] - rotated[2])
        engine, sim, _ = make_engine(**{
            "control.mode": "airbus",
            "airbus.smoothing_ms": 0.0,
            "airbus.rudder_smoothing_ms": 0.0,
            "airbus.rudder_deadzone_m": 0.0,
            "airbus.rudder_ignore_rotation": False,
            "airbus.rudder_pivot_x_m": offset[0],
            "airbus.rudder_pivot_y_m": offset[1],
            "airbus.rudder_pivot_z_m": offset[2],
        })
        left = controller("left", (0, 0, 0), grip=True,
                          orientation=(1.0, 0.0, 0.0, 0.0))
        self.tick(engine, left, controller("right"), 1.0)
        left = replace(left, orientation=q_roll, position=pos)
        tele = self.tick(engine, left, controller("right"), 1.01)
        self.assertAlmostEqual(tele.rudder, 0.0, places=3)

    def test_airbus_reverse_still_works_with_right_hand(self):
        # The left hand now owns the sidestick, so the right trigger gestures
        # (reverse idle interlock included) must still work unchanged.
        engine, sim, _ = make_engine(sim=FakeSim(throttle=0.0), **{
            "control.mode": "airbus",
            "airbus.smoothing_ms": 0.0,
            "airbus.rudder_smoothing_ms": 0.0,
        })
        right = controller("right", (0, 0, 0), trigger=True)
        self.tick(engine, controller("left"), right, 1.0)
        tele = self.tick(engine, controller("left"),
                         replace(right, position=(0, 0, 0.20)), 1.1)
        self.assertTrue(tele.reverse_active)

    def test_controller_loss_releases_yoke_and_throttle(self):
        engine, sim, _ = make_engine()
        left = controller("left", (0, 0, 0), grip=True)
        right = controller("right", (0, 0, 0), grip=True)
        self.tick(engine, left, right, 1.0)
        left = replace(left, position=(0.09, 0, 0))
        right = replace(right, position=(0, 0, -0.09))
        self.tick(engine, left, right, 1.1)
        # Both controllers lose pose.
        lost_left = replace(left, detected=False, connected=False,
                            pose_valid=False, position=None)
        lost_right = replace(right, detected=False, connected=False,
                             pose_valid=False, position=None)
        tele = self.tick(engine, lost_left, lost_right, 1.2)
        self.assertFalse(tele.left_grab)
        self.assertFalse(tele.right_grab)
        self.assertGreaterEqual(tele.aileron, 0.0)
        self.assertTrue(sim.throttle)


if __name__ == "__main__":
    unittest.main()
