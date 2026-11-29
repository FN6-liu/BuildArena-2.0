import io
from pathlib import Path
import unittest
from unittest.mock import patch

import numpy as np

from buildarena.rendering.trajectory import _pose_matrix, _read_frame


class TrajectoryFrameTests(unittest.TestCase):
    def read(self, seq=None, t=None):
        csv = ("sample_sequence,simulation_time,block_guid,x,y,z,qw,qx,qy,qz\n"
               "4,1.0,a,1,2,3,1,0,0,0\n4,1.0,b,0,2,3,1,0,0,0\n"
               "6,1.5,b,1,1,1,1,0,0,0\n")
        with patch.object(Path, "open", return_value=io.StringIO(csv)):
            return _read_frame(Path("telemetry.csv"), seq, t)

    def test_exact_or_nearest_keeps_only_observed_guids(self):
        self.assertEqual([r["block_guid"] for r in self.read(seq=4)[2]], ["a", "b"])
        self.assertEqual([r["block_guid"] for r in self.read(t=1.4)[2]], ["b"])
        self.assertEqual(self.read(t=1.25)[0], 4)
        for seq, t in [(5, None), (None, 2.0), (None, 0.1), (None, None), (6, 1.5)]:
            with self.subTest(seq=seq, t=t), self.assertRaises(ValueError):
                self.read(seq, t)

    def test_object_local_offset_is_scaled_then_rotated_into_recorded_position(self):
        row = dict(x=10, y=4, z=3, qw=1, qx=0, qy=0, qz=1, block_guid="a")
        transform = _pose_matrix(row, [2, 3, 4])
        np.testing.assert_allclose(transform @ [1, 0, 0, 1], [10, 6, 3, 1])
