import unittest
from references import candidates, reflect, aliases, nodes, shape


class ReferenceChecks(unittest.TestCase):
    def test_mask(self):
        axes = candidates(("P", [2 + 3j]), ("P", [-2 + 3j]), 1e-7)
        self.assertEqual(len(axes), 1)
        self.assertAlmostEqual(reflect(axes[0], 6 + 1j), -6 + 1j)

    def test_degenerate(self):
        self.assertFalse(candidates(("P", [0j]), ("P", [0j]), 1e-7))
        self.assertFalse(candidates(("C", [0j, 1]), ("C", [1j, 2]), 1e-7))

    def test_two_axes(self):
        seg = ("L", [0j, 1 + 0j])
        self.assertEqual(len(candidates(seg, seg, 1e-7)), 2)

    def test_swapped(self):
        axes = candidates(("L", [1 + 1j, 2 + 3j]), ("L", [-2 + 3j, -1 + 1j]), 1e-7)
        self.assertEqual(len(axes), 1)
        self.assertAlmostEqual(reflect(axes[0], 1 + 1j), -1 + 1j)

    def test_conflict(self):
        entities = [
            dict(
                kind="BTMSketchCurveSegment/BTCurveGeometryLine",
                raw=dict(message=dict(entityId="L")),
            ),
            dict(kind="BTMSketchPoint/", raw=dict(message=dict(entityId="L.start"))),
        ]
        m, bad = aliases(entities)
        self.assertEqual(bad, {"L.start"})
        self.assertEqual(m, {"L.end": (0, "endPointId")})

    def test_nested(self):
        q = dict(
            queries=[
                dict(
                    message=dict(
                        geometryIds=[], faceQuery=dict(message=dict(geometryIds=["X"]))
                    )
                )
            ]
        )
        self.assertEqual([x for n in nodes(q) for x in n.get("geometryIds", [])], ["X"])

    def test_clockwise(self):
        import math

        g = dict(
            typeName="BTCurveGeometryCircle",
            message=dict(
                xCenter=0, yCenter=0, xDir=1, yDir=0, radius=2, clockwise=True
            ),
        )
        e = dict(
            kind="BTMSketchCurveSegment/BTCurveGeometryCircle",
            raw=dict(message=dict(geometry=g, startParam=0, endParam=math.pi / 2)),
        )
        self.assertAlmostEqual(shape(e, "endPointId")[1][0], -2j)
