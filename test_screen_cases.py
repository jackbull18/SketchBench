import copy
import importlib.util
import random
import unittest


@unittest.skipUnless(
    importlib.util.find_spec("igraph") and importlib.util.find_spec("orjson"),
    "optional screening dependencies",
)
class StructureTests(unittest.TestCase):
    def setUp(self):
        from screen_cases import structure

        self.analyze = structure
        self.d = {
            "objects": [{"type": "Point2D", "loc": [i, 0]} for i in range(10)],
            "constraints": [
                {"type": "Incidence2D", "arguments": [i, i + 1]} for i in range(9)
            ]
            + [
                {"type": "MidPoint2D", "arguments": [0, 1, 4]},
                {
                    "type": "DirectionDistance2D",
                    "arguments": [2, 6],
                    "direction": [0, 1],
                },
            ],
        }
        self.key = self.analyze(self.d, 11)[1][0]

    def test_relabel(self):
        for seed in range(10):
            rng = random.Random(seed)
            d = copy.deepcopy(self.d)
            perm = list(range(10))
            rng.shuffle(perm)
            rng.shuffle(d["constraints"])
            for c in d["constraints"]:
                c["arguments"] = [perm[i] for i in c["arguments"]]
                c["arguments"][:2] = c["arguments"][:2][::-1]
            self.assertEqual(self.key, self.analyze(d, 11)[1][0])

    def test_roles_and_axes(self):
        d = copy.deepcopy(self.d)
        d["constraints"][9]["arguments"] = [4, 1, 0]
        self.assertNotEqual(self.key, self.analyze(d, 11)[1][0])
        self.d["constraints"][10]["direction"] = [1, 0]
        self.assertNotEqual(self.key, self.analyze(self.d, 11)[1][0])

    def test_disconnected(self):
        self.d["constraints"].pop(8)
        self.assertIsNone(self.analyze(self.d, 10)[1])

    def test_pairs(self):
        d = self.d
        d["constraints"][9] = {"type": "EqualDistance2D", "arguments": [1, 2, 4, 7]}
        k = self.analyze(d, 11)[1][0]
        d["constraints"][9]["arguments"] = [7, 4, 1, 2]
        self.assertEqual(k, self.analyze(d, 11)[1][0])
        d["constraints"][9]["arguments"] = [7, 1, 4, 2]
        self.assertNotEqual(k, self.analyze(d, 11)[1][0])
