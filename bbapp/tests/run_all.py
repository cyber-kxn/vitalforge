"""Run every bbapp test suite. Run:  python -m bbapp.tests.run_all"""

from __future__ import annotations

import importlib

MODULES = [
    "bbapp.tests.test_nutrition",
    "bbapp.tests.test_training",
    "bbapp.tests.test_theory",
    "bbapp.tests.test_connect",
    "bbapp.tests.test_web",
    "bbapp.tests.test_recipe",
]


def main() -> int:
    all_ok = True
    for name in MODULES:
        print(f"\n===== {name} =====")
        mod = importlib.import_module(name)
        all_ok &= mod._run_all()
    print("\n" + ("ALL SUITES PASSED" if all_ok else "SOME SUITES FAILED"))
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
