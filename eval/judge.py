"""LLM judge (FNA-36).

A second model reads one matchup result next to the real stats and scores
it 1-5 on three things the automatic checks can't see. It never sees which
pipeline version wrote the result, so it can't favor one.

The judge is a different model family from the pipeline (gpt-oss), so it
isn't grading its own writing. JUDGE_PROVIDER picks where it runs:
  groq    Qwen on Groq (default, free tier)
  gemini  Gemini (needs a key with billing enabled)

It does not judge who would really win the fight. That measures luck, not
prompt quality (same rule as the rest of the eval).
"""

import json
import os
import time

import requests

from app.pipeline import stage1

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
DEFAULT_MODELS = {"groq": "qwen/qwen3.8-27b", "gemini": "gemini-2.5-flash"}

CRITERIA = {
    "grounded": "Every claim about a fighter is supported by the stats given. "
                "Nothing is invented, and no stat is misread (for example, a "
                "defense percentage described as how often the opponent lands).",
    "reasoning": "The key factors are real differences in the stats, they "
                 "favor the right fighter, and the predicted winner follows "
                 "from them. A size or division gap is taken into account.",
    "clarity": "A fan could read it and understand why the pick was made. "
               "No filler, no contradictions between sections.",
}

SYSTEM = (
    "You grade MMA matchup analyses written by another AI. You get the real "
    "data for both fighters and the analysis. Score each criterion from 1 "
    "(poor) to 5 (excellent). Judge only what is written against the stats "
    "given. Do not judge whether the predicted winner is who would really "
    "win. Reply with JSON only."
)

# Gemini's structured-output format (a subset of OpenAPI schema).
RESPONSE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        **{name: {"type": "INTEGER"} for name in CRITERIA},
        "comment": {"type": "STRING"},
    },
    "required": [*CRITERIA, "comment"],
}

MAX_ATTEMPTS = 4


class JudgeError(RuntimeError):
    """The judge call failed. rate_limit=True means try again later."""

    def __init__(self, message, rate_limit=False):
        super().__init__(message)
        self.rate_limit = rate_limit


def build_prompt(result, fighters):
    # The judge sees exactly the data Stage 1 saw, so a fact the pipeline
    # was given never looks invented.
    stats = {}
    for key in ("fighter_a", "fighter_b"):
        f = fighters[result[key]["id"]]
        stats[f["id"]] = {k: v for k, v in f.items() if k not in stage1._SKIP}

    # Only the written analysis, not the version name.
    analysis = {"profiles": result["profiles"], "analysis": result["analysis"]}
    rubric = "\n".join(f"- {name}: {text}" for name, text in CRITERIA.items())

    return (
        f"Real stats:\n{json.dumps(stats, indent=2)}\n\n"
        f"Analysis to grade:\n{json.dumps(analysis, indent=2)}\n\n"
        f"Criteria:\n{rubric}\n\n"
        f"Give each criterion a score from 1 to 5, plus a one-sentence comment."
    )


def judge(result, fighters, provider=None, model=None):
    """Score one matchup result. Returns {"grounded", "reasoning", "clarity",
    "overall", "comment", "model"}, where overall is the average of the three."""
    provider = provider or os.getenv("JUDGE_PROVIDER", "groq")
    if provider not in DEFAULT_MODELS:
        raise JudgeError(f"Unknown JUDGE_PROVIDER '{provider}'")
    model = model or os.getenv("JUDGE_MODEL", DEFAULT_MODELS[provider])
    prompt = build_prompt(result, fighters)
    request = _groq_request if provider == "groq" else _gemini_request
    url, headers, body = request(model, prompt)

    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            resp = requests.post(url, headers=headers, json=body, timeout=120)
        except requests.RequestException as e:
            err = JudgeError(f"Could not reach the judge: {e}")
        else:
            if resp.status_code == 200:
                scores = _scores(_reply_text(provider, resp.json()))
                scores["model"] = model
                return scores
            err = JudgeError(f"Judge returned {resp.status_code}: {resp.text[:300]}",
                             rate_limit=resp.status_code == 429)
            if resp.status_code not in (429, 500, 503):
                raise err  # a bad key or bad request won't fix itself
        if attempt < MAX_ATTEMPTS:
            time.sleep(15 * attempt)  # Groq's limits reset each minute
    raise err


def _groq_request(model, prompt):
    key = os.getenv("GROQ_API_KEY")
    if not key:
        raise JudgeError("GROQ_API_KEY is not set")
    fields = ", ".join(f'"{name}": 1-5' for name in CRITERIA)
    body = {
        "model": model,
        "temperature": 0,
        "max_tokens": 600,  # the free tier caps Qwen's output per minute
        "reasoning_effort": "none",  # just the scores, no long thinking
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": f'{prompt}\n\nReply as {{{fields}, "comment": "..."}}'},
        ],
    }
    return GROQ_URL, {"Authorization": f"Bearer {key}"}, body


def _gemini_request(model, prompt):
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        raise JudgeError("GEMINI_API_KEY is not set")
    body = {
        "systemInstruction": {"parts": [{"text": SYSTEM}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0,
            "responseMimeType": "application/json",
            "responseSchema": RESPONSE_SCHEMA,
        },
    }
    return GEMINI_URL.format(model=model), {"x-goog-api-key": key}, body


def _reply_text(provider, reply):
    try:
        if provider == "groq":
            return reply["choices"][0]["message"]["content"]
        return reply["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError, TypeError) as e:
        raise JudgeError(f"Judge reply had no text: {e}") from e


def _scores(text):
    try:
        data = json.loads(text)
        scores = {name: int(data[name]) for name in CRITERIA}
    except (KeyError, IndexError, ValueError, TypeError) as e:
        raise JudgeError(f"Judge reply was not the expected JSON: {e}") from e

    for name, value in scores.items():
        if not 1 <= value <= 5:
            raise JudgeError(f"Judge gave {name} a score of {value}, outside 1-5")
    scores["overall"] = round(sum(scores.values()) / len(CRITERIA), 2)
    scores["comment"] = str(data.get("comment", ""))[:300]
    return scores
