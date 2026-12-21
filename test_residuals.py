import unittest
import numpy as np
from rank_probe import inspect
from residuals import values, quantity, Skip, CORE


def point(z):
    return ("P", [complex(z)])


def line(a, b):
    return ("L", [complex(a), complex(b)])


def circle(c, r):
    return ("C", [complex(c), r])


class ResidualTests(unittest.TestCase):
    def test_units_and_unsupported(self):
        self.assertAlmostEqual(quantity(".3 in"), 0.00762)
        self.assertAlmostEqual(quantity("2.54e1 mm"), 0.0254)
        for expr in ["#var", "2+3 mm", "nan m", "1 deg", "2"]:
            with self.assertRaises(Skip):
                quantity(expr)
        with self.assertRaises(Skip):
            values("FIX", {"localFirst": point(0)}, {})

    def test_cases(self):
        x = line(0, 2)
        y = line(0, 2j)
        p = point(1)
        c = circle(1j, 1)
        tests = [
            ("COINCIDENT", [point(0), c], {}),
            ("HORIZONTAL", [x], {}),
            ("VERTICAL", [y], {}),
            ("PARALLEL", [x, line(1j, 1j + 4)], {}),
            ("PERPENDICULAR", [x, y], {}),
            ("TANGENT", [x, c], {}),
            ("CONCENTRIC", [c, circle(1j, 3)], {}),
            ("EQUAL", [x, y], {}),
            ("MIDPOINT", [p, x], {}),
            ("RADIUS", [c], {"length": "1000 mm"}),
            ("DIAMETER", [c], {"length": "200 cm"}),
            ("LENGTH", [x], {"direction": "MINIMUM", "length": "2 m"}),
            ("ANGLE", [x, y], {"angle": "90 deg"}),
            (
                "DISTANCE",
                [x, line(3j, 3j + 1)],
                {"direction": "MINIMUM", "length": "-3 m"},
            ),
        ]
        self.assertEqual({k for k, _, _ in tests} | {"MIRROR", "FIX"}, CORE)
        for k, objs, params in tests:
            with self.subTest(k=k):
                row, weak = values(k, dict(enumerate(objs)), params)
                self.assertLess(max(map(abs, row)), 1e-12)
                self.assertEqual(weak, k in ("TANGENT", "DISTANCE", "ANGLE"))
        self.assertAlmostEqual(abs(values("COINCIDENT", {0: p, 1: y}, {})[0][0]), 1)
        self.assertAlmostEqual(
            abs(values("TANGENT", {0: c, 1: circle(5j, 1)}, {})[0][0]), 2
        )

    def test_mirror(self):
        args = dict(localFirst=point(1), localSecond=point(-1), localMirror=line(0, 1j))
        self.assertEqual(values("MIRROR", args, {})[0], [0j])
        args["localMirror"] = line(1, 1 + 1j)
        self.assertAlmostEqual(abs(values("MIRROR", args, {})[0][0]), 2)

    def test_rank(self):
        m, ranks = inspect(
            lambda z: np.array([z[0] - z[1], 2 * (z[0] - z[1])]), np.ones(3), 1.0
        )
        self.assertEqual((m, ranks), (2, [1] * 4))
