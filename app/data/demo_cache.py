"""Demo mode: saved matchup results (FNA-15 demo layer).

With no API key, the app can't call the AI, so it serves saved answers
instead. They come from the eval sweep: real pipeline output for the 10 test
matchups in every version, copied here by `python -m eval.make_demo`.

Anyone can run the app this way without signing up for anything. Matchups
outside the saved set need a Groq key.
"""

import json
from pathlib import Path

DEMO_PATH = Path(__file__).parent / "demo_results.json"

_cache = None


def _load():
    global _cache
    if _cache is None:
        if DEMO_PATH.exists():
            with open(DEMO_PATH, encoding="utf-8") as f:
                _cache = json.load(f)
        else:
            _cache = {"results": {}}
    return _cache


def _key(id_a, id_b, version):
    return f"{id_a}|{id_b}|{version}"


def lookup(id_a, id_b, version):
    """The saved result for this matchup and version, in either fighter
    order, or None if it isn't in the demo set."""
    results = _load()["results"]
    return results.get(_key(id_a, id_b, version)) or results.get(_key(id_b, id_a, version))


def pairs():
    """Every saved matchup once, as (fighter_a, fighter_b) summaries, for
    the "try one of these" list on the page."""
    seen, out = set(), []
    for result in _load()["results"].values():
        a, b = result["fighter_a"], result["fighter_b"]
        if (a["id"], b["id"]) not in seen:
            seen.add((a["id"], b["id"]))
            out.append({"fighter_a": a, "fighter_b": b})
    return out
