"""Tests for Pillar 3 (theory hub): load, search, tag lookup, related links.

Run:  python -m bbapp.tests.test_theory
"""

from __future__ import annotations

from bbapp.theory import TheoryHub

HUB = TheoryHub.from_default()


def test_loads_entries():
    assert len(HUB) >= 6
    for e in HUB.all():
        assert e.id and e.title and e.summary and e.body
        assert e.tags  # every entry is tagged for in-context surfacing


def test_search_finds_by_content_and_tags():
    hits = HUB.search("protein")
    assert any(e.id == "protein-intake" for e in hits)
    assert HUB.search("") == []


def test_by_tag_returns_matching_entries():
    protein_topics = {e.id for e in HUB.by_tag("protein")}
    assert {"protein-intake", "protein-distribution"} <= protein_topics
    # multi-tag is an OR
    mixed = {e.id for e in HUB.by_tag("sleep", "volume")}
    assert {"recovery-sleep", "training-volume"} <= mixed


def test_related_links_resolve():
    rel = {e.id for e in HUB.related("protein-intake")}
    assert "energy-balance" in rel
    # every related id across the hub resolves to a real entry
    for e in HUB.all():
        for r in e.related:
            assert r in {x.id for x in HUB.all()}, f"{e.id} -> dangling {r}"


def test_card_renders_full_body():
    card = HUB.get("progressive-overload").card(full=True)
    assert "Progressive Overload" in card
    assert "tags:" in card


def _run_all():
    tests = [v for k, v in sorted(globals().items())
             if k.startswith("test_") and callable(v)]
    passed = 0
    for t in tests:
        try:
            t()
        except AssertionError as e:
            print(f"FAIL  {t.__name__}\n      {e}")
        except Exception as e:  # noqa: BLE001
            print(f"ERROR {t.__name__}: {type(e).__name__}: {e}")
        else:
            print(f"ok    {t.__name__}")
            passed += 1
    print(f"\n{passed}/{len(tests)} passed")
    return passed == len(tests)


if __name__ == "__main__":
    raise SystemExit(0 if _run_all() else 1)
