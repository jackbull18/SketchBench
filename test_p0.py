import unittest, copy
from p0 import make
from p0_verify import verify, decode


def sample():
    return dict(
        id="001-111",
        types="LL",
        scale=1.0,
        reference=[0.0, 0.0, 1.0, 0.0, 1.0, 0.0, 1.0, 1.0],
        constraints=[
            ["HORIZONTAL", {"a": [0, "entityId"]}, {}],
            ["COINCIDENT", {"a": [0, "endPointId"], "b": [1, "startPointId"]}, {}],
            [
                "LENGTH",
                {"a": [0, "entityId"]},
                {"length": "1 m", "direction": "MINIMUM"},
            ],
            ["VERTICAL", {"a": [1, "entityId"]}, {}],
        ],
    )


class TestP0(unittest.TestCase):
    def test_generate(self):
        s = sample()
        row, _ = make(s)
        self.assertEqual(row, make(s)[0])
        self.assertEqual(
            set(c["method"] for c in row["cases"]),
            {"global", "local", "incremental", "dimension"},
        )
        for c in row["cases"]:
            verify(s, decode(s, s["reference"]), c)

    def test_reject(self):
        s = sample()
        ref = decode(s, s["reference"])
        row, _ = make(s)
        case = next(c for c in row["cases"] if c["method"] == "dimension")
        for field, val in [
            ("before", 7),
            ("target", 0),
            ("initial", s["reference"]),
            ("initial", [0.0] * 8),
        ]:
            with self.assertRaises(ValueError):
                verify(s, ref, dict(case, **{field: val}))

    def test_dependent(self):
        s = sample()
        s["constraints"].append(copy.deepcopy(s["constraints"][0]))
        _, counts = make(s)
        self.assertEqual(counts["incremental", "HORIZONTAL", "no_first_order"], 2)
