# Fight Night Analyzer

CPSC 362 term project by Cherise Guerra.

A web app that takes two UFC fighters and writes an AI breakdown of the
matchup: each fighter's strengths and weaknesses, the key factors in the
fight, each fighter's path to victory, and a predicted winner.

Behind the page is a two-stage AI pipeline. The project built four versions
of that pipeline (v1 to v4) and an evaluation harness that measures whether
each version actually improved. The write-up is in
[eval/REPORT.md](eval/REPORT.md).

## Quick start (about 5 minutes)

You need Python 3.10 or newer.

**Easiest: double-click launcher.** Download or unzip the project, then
double-click `run.bat` (Windows) or `run.sh` (Linux / macOS). The first run
sets everything up (about a minute), then the app opens in your browser in
demo mode.

**Or by hand, Linux / macOS**

```bash
git clone https://github.com/CGuerra19/CPSC362_Fight_Night.git
cd CPSC362_Fight_Night
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python main.py
```

**Or by hand, Windows (PowerShell)**

```powershell
git clone https://github.com/CGuerra19/CPSC362_Fight_Night.git
cd CPSC362_Fight_Night
python -m venv venv
venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
python main.py
```

Then open **http://127.0.0.1:5000** in a browser.

## Using the app

1. Type a fighter's name in each box and pick from the suggestions.
2. Click **Analyze**.

### Demo mode (no API key needed)

Out of the box the app runs in **demo mode**. The page shows a row of demo
matchups. Click one, then Analyze, and a saved analysis appears right away.
These are real outputs from the pipeline, saved during the evaluation.

Any other matchup needs an API key, and the page will say so.

### Live mode (free Groq key)

1. Make a free account at https://console.groq.com and create an API key.
2. Either:
   - paste it on the page under **Use your own API key** (used for that one
     request and never saved), or
   - put it in `.env` so every request uses it:

     ```
     LLM_PROVIDER=groq
     GROQ_API_KEY=gsk_your_key_here
     ```

     and restart `python main.py`.

A live analysis takes about a minute (v3 averaged 65 seconds). Groq's free tier allows about one
analysis per minute; a second one sooner may wait or show a "busy" message.

## How it works

```
fighter stats ──► Stage 1 (one call per fighter) ──► two FighterProfiles
                                                          │
                                                          ▼
                                    Stage 2 ──► MatchupAnalysis (winner, factors, paths)
```

- **Stage 1** turns one fighter's raw stats into a profile: style, strengths,
  weaknesses, and the key stats with what each one means.
- **Stage 2** compares the two profiles and picks a winner.
- Every AI reply is checked against a strict schema. A reply that breaks it
  is sent back once with the list of problems.

### Pipeline versions

Each version adds one change to the one before it, so a change in the scores
can be tied to a single cause.

| Version | Change |
|---|---|
| v1 | Plain prompts (the baseline) |
| v2 | + explains what each stat means, + tells Stage 2 both fighters' divisions |
| v3 | + Groq strict schema mode, + temperature 0 |
| v4 | + every key factor must cite the stats it rests on |

The web app runs the version named by `PIPELINE_VERSION` in `.env`. The
default is **v3**, which scored best in the evaluation.

## Tests

```bash
python -m unittest discover tests -v
```

23 test cases covering the page, fighter search, input checks, demo mode,
live mode with every kind of AI failure (broken reply, busy, daily limit used
up, bad key), the fighter data rules, and the eval checks. They need no API
key or internet: the AI is replaced by a fake that replays a saved answer.

## Evaluation

The eval runs 10 labeled matchups (`eval/test_cases.json`) through all four
versions and scores every result three ways:

| Check | What it measures | How |
|---|---|---|
| Fact coverage | Are the quoted stats correct, and are the important ones there? | Code compares every cited number with `fighters.json` |
| Forbidden claims | Does it say things the data rules out (wrong style, edge given to the wrong fighter, "undefeated" for someone with losses)? | Code, rules per test case |
| Judge | Is it grounded, well reasoned, and clear? (1-5 each) | A second AI model (Qwen) that never sees which version wrote it |

**Result:** v3 scored best (judge 4.93 out of 5, no forbidden claims, every
reply right on the first try). v2's stat explanations and weight classes
ended v1's misreading of defense stats and made size gaps count, and v4's
evidence rule made the reasoning worse, not better. Full write-up: [eval/REPORT.md](eval/REPORT.md);
score tables: [eval/results/summary.md](eval/results/summary.md).

Who would really win a fight is deliberately **not** scored. That measures
luck, not the quality of the analysis.

```bash
python -m eval.run_eval              # run every case through every version
python -m eval.run_eval --summary    # print the score table
python -m eval.make_demo             # copy the results into the demo set
```

Results save after every run to `eval/results/results.jsonl`. Groq's free
tier has a daily limit, so a full sweep may stop partway; running the same
command again picks up where it stopped.

## Managing fighters

The fighter stats come from ufc.com athlete pages (loss methods from
Wikipedia), last updated 2026-12-06.

```bash
python manage.py list                                  # one line per fighter
python manage.py show islam-makhachev                  # full record
python manage.py add                                   # new fighter (asks for each field)
python manage.py result islam-makhachev win submission # after an event
python manage.py set islam-makhachev striking.slpm 2.41
python manage.py validate                              # check the whole file
```

Every change is validated before it is saved.

## API

| Route | What it does |
|---|---|
| `GET /` | The web page |
| `GET /api/fighters?q=hol` | Name autocomplete |
| `POST /api/matchup` | Runs a matchup. Body: `{"fighter_a": "<id>", "fighter_b": "<id>"}`, optional `"version"` (v1-v4) and `"api_key"` |
| `GET /api/demo` | The matchups available in demo mode |
| `GET /api/health` | Configuration and data status |

Errors come back as `{"error": "<one plain sentence>"}`.

## Project layout

```
main.py                 start the app: python main.py
run.bat / run.sh         double-click launchers (set up + start the app)
manage.py               fighter database command-line tool
app/
  routes.py             web routes
  data/
    fighters.json       fighter stats
    load_fighters.py    the only code that reads or writes fighters.json
    demo_results.json   saved analyses for demo mode
    demo_cache.py       looks up demo results
  pipeline/
    stage1.py           stats -> FighterProfile
    stage2.py           two profiles -> MatchupAnalysis
    schemas.py          the output rules both stages must follow
    llm.py              talks to Groq, retries rate limits
    guard.py            re-asks on a bad reply, plain-English errors
    versions.py         v1-v4 settings
    dispatcher.py       runs one matchup through any version
  templates/index.html  page layout
  static/               app.js (page behavior), style.css
eval/
  test_cases.json       10 labeled matchups
  checks.py             fact coverage and forbidden-claim checks
  judge.py              the AI judge
  run_eval.py           runs the sweep and writes the results
  make_demo.py          copies results into demo mode
  results/              results.jsonl and summary.md
tests/
  test_app.py           23 app test cases (python -m unittest discover tests -v)
```

## Troubleshooting

| Problem | Fix |
|---|---|
| "This matchup isn't in the demo set" | Pick a demo matchup, or add a Groq key (see Live mode) |
| "The AI service is busy" | Free tier per-minute limit. Wait a minute and try again |
| "The AI service rejected the API key" | Check the key was copied in full, with no spaces |
| Port 5000 already in use | Stop the other program, or change the port in `main.py` |
