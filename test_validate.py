import unittest, copy
from validate import validate, unique, finite


def obj(t, **kw):
    return dict(type=t, changeStatus="NotChanged", **kw)


def constraint(t, args, **kw):
    return dict(type=t, arguments=args, solveMethodStatus="Unknown", **kw)


def example():
    s = dict(
        LinearTolerance=1e-6,
        AngularTolerance=1e-7,
        objects=[
            obj("Point2D", loc=[0, 0], id=55),
            obj("Point2D", loc=[1, 0], id=99),
            obj("Segment2D", points=[0, 1]),
        ],
        variables=[dict(val=5, changeStatus="Unknown")],
        constraints=[
            constraint("MidPoint2D", [0, 1, 0]),
            constraint("VariableFixation2D", [0]),
        ],
        dragTranslations=[dict(objectId=1, translation=[3, 4])],
    )
    return dict(Replay="Drag", Result="Unknown", Input=s, Output=copy.deepcopy(s))


class Checks(unittest.TestCase):
    def test_positive(self):
        validate(example())

    def test_negative(self):
        for path, value in [
            (["Replay"], "Bad"),
            (["Result"], "Bad"),
            (["Input", "AngularTolerance"], 1),
            (["Input", "objects", 2, "points"], [0, 2]),
            (["Input", "objects", 0, "loc"], [1, True]),
            (["Input", "objects", 0, "id"], 7),
            (["Input", "constraints", 1, "arguments"], [1]),
            (["Input", "constraints", 0, "arguments"], [0, 1, 2]),
            (["Input", "constraints", 0], constraint("Symmetry2D", [0, 1, 0])),
            (["Input", "constraints", 0], constraint("EqualRadius2D", [0, 1])),
            (["Input", "dragTranslations", 0, "objectId"], 55),
            (
                ["Input", "objects", 2],
                obj(
                    "Spline2D",
                    points=[0, 1],
                    weights=[1],
                    degree=1,
                    knots=[0, 0, 1, 1],
                    periodic=False,
                ),
            ),
            (
                ["Input", "constraints", 1],
                constraint("EqualParameter2D", [0], constraints=[0, 1]),
            ),
            (
                ["Input", "equations"],
                [dict(type="GenericCallback", solveMethodStatus="Unknown")],
            ),
            (
                ["Input", "equations"],
                [
                    dict(
                        type="LinearEquation",
                        descriptors=[dict(index=0, type="Variable", variableIndex=1)],
                        coef=0,
                        multipliers=[1],
                        solveMethodStatus="Unknown",
                    )
                ],
            ),
        ]:
            with self.subTest(path=path):
                d = example()
                r = d
                for k in path[:-1]:
                    r = r[k]
                r[path[-1]] = value
                with self.assertRaises(ValueError):
                    validate(d)

    def test_json(self):
        with self.assertRaises(ValueError):
            unique([("a", 1), ("a", 2)])
        with self.assertRaises(ValueError):
            finite("NaN")
