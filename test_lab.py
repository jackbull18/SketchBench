import sys, json, tempfile, unittest
from pathlib import Path
from ingest import convert
from compare import check, run


class Tests(unittest.TestCase):
    def setUp(self):
        e = dict(typeName="line", message=dict(entityId="L", startPointId="A"))
        c = dict(
            message=dict(
                constraintType="FIX",
                parameters=[
                    dict(
                        typeName="string",
                        message=dict(parameterId="localFirst", value="A"),
                    )
                ],
            )
        )
        self.c = convert("id", dict(entities=[e], constraints=[c]))

    def test_endpoint(self):
        self.assertEqual(
            self.c["constraints"][0]["refs"], [["localFirst", 0, "startPointId"]]
        )

    def test_invalid(self):
        with self.assertRaises(ValueError):
            check(
                dict(status="ok", full=True, ms=0, max_residual=0, remaining=[0]),
                self.c,
            )

    def test_pair(self):
        def stub(full):
            r = dict(
                status="ok",
                full=full,
                ms=1,
                max_residual=0,
                remaining=[] if full else [0],
            )
            return [sys.executable, "-c", f"print({json.dumps(r)!r})"]

        with tempfile.TemporaryDirectory() as d:
            r = run(
                map(
                    json.dumps,
                    [self.c, dict(self.c, id="b"), dict(self.c, issues=["external"])],
                ),
                dict(PSCS=stub(False), DCM=stub(True)),
                Path(d) / "test",
            )
            self.assertEqual(r["patterns"][0]["n"], 2)
            self.assertEqual(r["counts"]["full_01"], 2)
            self.assertEqual(r["counts"]["excluded"], 1)
