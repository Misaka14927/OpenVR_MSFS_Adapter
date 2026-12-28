import math
import unittest

from ovrmsfs.quat import (
    quat_conjugate, quat_from_matrix, quat_mul, quat_rotate,
)


class QuaternionTests(unittest.TestCase):
    def test_identity_matrix(self):
        q = quat_from_matrix([
            [1.0, 0.0, 0.0, 12.0],
            [0.0, 1.0, 0.0, 1.0],
            [0.0, 0.0, 1.0, -3.0],
        ])
        self.assertAlmostEqual(q[0], 1.0, places=6)
        for value in q[1:]:
            self.assertAlmostEqual(value, 0.0, places=6)

    def test_z_rotation_matrix(self):
        q = quat_from_matrix([
            [0.0, -1.0, 0.0, 0.0],
            [1.0, 0.0, 0.0, 0.0],
            [0.0, 0.0, 1.0, 0.0],
        ])
        self.assertAlmostEqual(q[0], math.sqrt(0.5), places=6)
        self.assertAlmostEqual(q[3], math.sqrt(0.5), places=6)

    def test_relative_rotation_moves_up_vector(self):
        half = math.radians(15.0)
        pitch = (math.cos(half), math.sin(half), 0.0, 0.0)
        up = quat_rotate(pitch, (0.0, 1.0, 0.0))
        self.assertAlmostEqual(math.degrees(math.asin(up[2])), 30.0, places=5)

    def test_mul_conjugate_identity(self):
        q = (0.70710678, 0.0, 0.70710678, 0.0)
        result = quat_mul(quat_conjugate(q), q)
        self.assertAlmostEqual(result[0], 1.0, places=6)


if __name__ == "__main__":
    unittest.main()
