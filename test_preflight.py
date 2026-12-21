import unittest, json
from replay_preflight import trial, measure
from validate import validate


class Preflight(unittest.TestCase):
    def test_segment(self):
        s = dict(
            types="LP",
            constraints=[
                [
                    "MIDPOINT",
                    {"localEntity1": [1, "entityId"], "localEntity2": [0, "entityId"]},
                    {},
                ],
                [
                    "LENGTH",
                    {"a": [0, "entityId"]},
                    {"length": "2 m", "direction": "MINIMUM"},
                ],
            ],
        )
        d = json.loads(json.dumps(trial(s, [0, 0, 2, 0, 1, 0])))
        validate(d)
        self.assertEqual(d["Input"]["constraints"][0]["arguments"], [0, 1, 3])
        self.assertEqual(list(measure(d["Input"])), [0, 0, 0, 0])

    def test_radius_threshold(self):
        s = dict(
            types="C",
            constraints=[["DIAMETER", {"a": [0, "entityId"]}, {"length": "2 m"}]],
        )
        e = next(measure(trial(s, [0, 0, 1.00000008])["Input"]))
        self.assertLess(e, 1e-7)
        self.assertGreater(2 * e, 1e-7)

    def test_projection(self):
        s = dict(
            types="PP",
            constraints=[
                ["HORIZONTAL", {"a": [0, "entityId"], "b": [1, "entityId"]}, {}]
            ],
        )
        self.assertEqual(list(measure(trial(s, [0, 1, 5, 0])["Input"])), [1])
        s["constraints"][0][0] = "VERTICAL"
        self.assertEqual(list(measure(trial(s, [0, 1, 5, 0])["Input"])), [5])

    def test_center(self):
        s = dict(
            types="CP",
            constraints=[
                ["COINCIDENT", {"a": [0, "centerId"], "b": [1, "entityId"]}, {}]
            ],
        )
        d = trial(s, [0, 0, 2, 1, 0])
        validate(d)
        a = d["Input"]
        self.assertEqual(a, d["Output"])
        self.assertIsNot(a, d["Output"])
        self.assertEqual(a["constraints"][1]["type"], "Concentricity2D")
        self.assertEqual(list(measure(a)), [1, 0])
        self.assertEqual((a["LinearTolerance"], a["AngularTolerance"]), (1e-8, 1e-11))

    def test_line(self):
        s = dict(
            types="LP",
            constraints=[
                ["COINCIDENT", {"a": [0, "entityId"], "b": [1, "entityId"]}, {}]
            ],
        )
        a = trial(s, [1, 2, 1, 4, 2, 5])["Input"]
        self.assertEqual(a["objects"][2]["type"], "Line2D")
        self.assertEqual(list(measure(a)), [1, 0, 0])
        with self.assertRaises(ValueError):
            trial(s, [1, 2, 1, 2, 2, 5])
