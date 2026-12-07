"""Copy the eval sweep's results into the app's demo set.

    python -m eval.make_demo

Run after a sweep. Only successful runs are copied. The app serves these
when it has no API key (see app/data/demo_cache.py).
"""

import json
from datetime import date

from app.data.demo_cache import DEMO_PATH

from .run_eval import read_results


def main():
    results = {}
    for r in read_results():
        if r["status"] != "ok":
            continue
        res = r["result"]
        results[f"{res['fighter_a']['id']}|{res['fighter_b']['id']}|{r['version']}"] = res

    data = {
        "about": "Saved pipeline output from the eval sweep, served when the app has no API key.",
        "built": date.today().isoformat(),
        "results": results,
    }
    with open(DEMO_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
        f.write("\n")
    print(f"Saved {len(results)} demo results to {DEMO_PATH}")


if __name__ == "__main__":
    main()
