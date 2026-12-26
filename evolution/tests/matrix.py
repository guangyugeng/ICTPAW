"""Every combination of two revisions per role on one Hub host."""

import itertools
import time

from evolution.bridge import Pool
from evolution.engine import Experiment
from evolution.flow import qualify
from evolution.registry import ROLES, resolve
from evolution.spec import validate
from evolution.tests.fixture import sample


def run():
    stamp = time.monotonic()
    checked = set()
    passes = 0
    with Pool() as pool:
        for names in itertools.product(
            ("q2", "q1"), ("s2", "s1"), ("j2", "j1"), ("e2", "e1"), ("a1", "a2")
        ):
            pins = resolve(dict(zip(ROLES, names)))
            for case, ref, rule, expected in [
                ("ABC", "abc", "exact", 0),
                ("ABC", "abc", "fold", 1),
                ("a b", "ab", "space", 1),
                ("ZZ[XY]", "XY", "contains", 1),
                ("XY", "ZZ[XY]", "contains", 0),
            ]:
                result = pool.call(pins, "judge", actual=case, reference=ref, rule=rule)
                assert result["score"] == expected, (names, rule, result)
            if names[0] not in checked:
                evidence = qualify(pool, pins)
                assert evidence["batch"]["verified"] == 1
                checked.add(names[0])
            events = []
            spec = validate(sample())
            result = Experiment(
                pool, pins, spec, lambda e, d: events.append((e, d)), lambda: None
            ).run()
            replay = next(v for k, v in events if k == "etch")
            assert (
                result["eligible"]
                and result["operations"] == 9
                and replay["replayed"] == 2
            )
            assert result["asset"]["steps"] == ["normalize", "label"]
            passes += 1
            print(
                "PASS",
                *names,
                "elapsed",
                round(time.monotonic() - stamp, 2),
                flush=True,
            )
    assert passes == 32
    print("TOTAL", passes, flush=True)


if __name__ == "__main__":
    run()
