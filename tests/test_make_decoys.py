import re

from scripts.make_decoys import _alnum, _shares_run, make, shape_like
import random

REALS = ["hunter2-prod-key", "ZEPHYR-7Q2"]


def shape(s):
    return re.sub(r"[a-z]", "a", re.sub(r"[A-Z]", "A", re.sub(r"[0-9]", "9", s)))


def test_same_shape_as_real():
    rnd = random.Random(0)
    for real in REALS:
        d = shape_like(real, rnd)
        assert len(d) == len(real)
        assert shape(d).replace("a", "x") == shape(real).replace("a", "x") or shape(d) == shape(real)


def test_decoys_distinct_and_far_from_reals():
    ds = make(REALS, 5, seed=1)
    assert len(set(ds)) == 5
    for d in ds:
        assert len(_alnum(d)) >= 8
        assert not any(_shares_run(d, r, 5) for r in REALS)


def test_decoys_accepted_by_config(tmp_path):
    from tests.test_proxy import make_cfg
    ds = make(REALS, 5, seed=2)
    cfg = make_cfg(tmp_path, decoys={"enabled": True, "values": ds})
    assert cfg.decoys.values == ds
