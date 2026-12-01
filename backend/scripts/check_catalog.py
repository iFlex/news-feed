"""Fetch every catalog entry live and report which ones work.

Usage (from backend/):  .venv\\Scripts\\python scripts\\check_catalog.py
"""

import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.adapters import get_adapter  # noqa: E402
from app.adapters.base import FetchContext  # noqa: E402
from app.catalog import load_catalog  # noqa: E402
from app.http import make_client  # noqa: E402


def check(entry):  # type: ignore[no-untyped-def]
    try:
        with make_client() as client:
            result = get_adapter(entry.type).fetch(entry.config, FetchContext(client))
        if not result.items:
            return entry, "EMPTY", "no items"
        return entry, "OK", f"{len(result.items)} items"
    except Exception as exc:  # noqa: BLE001
        return entry, "FAIL", f"{type(exc).__name__}: {str(exc)[:120]}"


def main() -> int:
    _, entries = load_catalog()
    # arXiv asks clients to space requests out, and GitHub search allows ~10 requests/minute
    # without a token, so check those one at a time.
    sequential = [e for e in entries if e.type in ("arxiv", "github")]
    others = [e for e in entries if e.type not in ("arxiv", "github")]
    with ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(check, others))
    for entry in sequential:
        results.append(check(entry))
        if entry.type == "github":
            time.sleep(7)

    bad = [r for r in results if r[1] != "OK"]
    for entry, status, detail in sorted(results, key=lambda r: (r[1] == "OK", r[0].group, r[0].name)):
        print(f"{status:<5} {entry.group:<28} {entry.name:<45} {detail}")
    print(f"\n{len(results) - len(bad)}/{len(results)} OK")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
