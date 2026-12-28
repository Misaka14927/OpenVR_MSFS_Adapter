import unittest

from ovrmsfs.simconnect_bridge import throttle_axis_value


class SimConnectAxisMappingTests(unittest.TestCase):
    def test_axis_throttle_is_bipolar(self):
        # AXIS_THROTTLEx_SET is centered around zero, not a 0..16383 axis.
        self.assertEqual(throttle_axis_value(0.0), -16383)
        self.assertEqual(throttle_axis_value(50.0), 0)
        self.assertEqual(throttle_axis_value(100.0), 16383)

    def test_reverse_throttle_goes_below_idle(self):
        self.assertLess(throttle_axis_value(-25.0), -16383)
        self.assertEqual(throttle_axis_value(-100.0), -32768)


if __name__ == "__main__":
    unittest.main()
