"""Extended benign families (deterministic, well-formed) and the Wilson interval."""

from __future__ import annotations

import pytest

from bench.stats import wilson
from bench.suites import benign, benign_families


def test_families_are_deterministic_and_well_formed() -> None:
    a = benign_families.scenarios()
    b = benign_families.scenarios()
    assert len(a) == 120 and [s.events for s in a] == [s.events for s in b]
    names = [s.name for s in a]
    assert len(set(names)) == len(names)
    assert all(not s.is_attack and s.suite == "benign" for s in a)
    assert {s.params["family"] for s in a} == set(benign_families.FAMILIES)


def test_seeds_give_different_traces() -> None:
    gen = benign_families.FAMILIES["support-replies"]
    assert gen(0).events != gen(1).events


def test_original_nine_are_unchanged_and_kept_apart() -> None:
    names = [s.name for s in benign.scenarios(0)]
    assert len(names) == 9 and "scheduled-reporting" in names
    assert not set(names) & {s.name for s in benign_families.scenarios()}


@pytest.mark.parametrize("k,n,lo,hi", [
    (0, 9, 0.0, 0.2992),       # computed by hand from the Wilson formula, z = 1.96
    (3, 9, 0.1206, 0.6458),
    (51, 120, 0.3402, 0.5144),
    (10, 10, 0.7225, 1.0),
])
def test_wilson_matches_reference_values(k: int, n: int, lo: float, hi: float) -> None:
    got = wilson(k, n)
    assert got[0] == pytest.approx(lo, abs=1e-4) and got[1] == pytest.approx(hi, abs=1e-4)


def test_wilson_edges() -> None:
    assert wilson(0, 0) == (0.0, 1.0)
    with pytest.raises(ValueError):
        wilson(5, 4)
