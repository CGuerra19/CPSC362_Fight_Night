# Evaluation report: did each pipeline version improve? (FNA-32)

## The question

The app's AI pipeline went through four versions. Each one adds a single
change to the one before it:

| Version | Change | What it was meant to fix |
|---|---|---|
| v1 | Plain prompts | Baseline |
| v2 | Explains what each stat means; tells Stage 2 both fighters' divisions | v1 misread stats (a 60% *defense* rate read as "opponents land 60%") and ignored size gaps between divisions |
| v3 | Groq strict schema mode; temperature 0 | Replies in the wrong shape; the same matchup giving different answers |
| v4 | Every key factor must cite the stats it rests on | Factors that sound right but aren't tied to any number |

Because each version changes one thing, a change in the scores can be
traced to that one change.

## Setup

- **Test cases:** 10 labeled matchups (`eval/test_cases.json`) chosen to
  cover different situations: grappler vs striker, striker vs striker,
  same division, cross-division, and an extreme size gap (heavyweight vs
  bantamweight). Each case lists the stats a good analysis should use and
  the claims that would be wrong.
- **Runs:** every case through every version, 40 runs in total, one run each,
  on 2026-12-06 and 2026-12-07. All 40 completed and all 40 were judged.
- **Pipeline model:** `openai/gpt-oss-120b` on Groq.
- **Fighter data:** all 8 fighters re-sourced from ufc.com (loss methods from
  Wikipedia) on 2026-12-06, before any scored run (FNA-40).
- **Repairs:** a reply in the wrong shape is sent back once with its
  problems listed, the same as in the live app.

## What was measured

| Measure | Question it answers | How |
|---|---|---|
| Stat accuracy | Of the stats the analysis quotes, how many have the right value? | Code compares each number with `fighters.json` |
| Expected stats cited | Did it use the stats that matter for this matchup? | Code, against each case's list |
| Forbidden claims | Did it say something the data rules out? | Code: wrong style labels, an edge given to the wrong fighter, "undefeated" for a fighter with losses, a defense stat explained without any defense meaning |
| Judge (1-5) | Is it grounded, well reasoned, and clear? | A second model (Qwen 3.8 27B) that sees the same data the pipeline saw, and **not** which version wrote the analysis |
| First try | Did every reply have the right shape without a re-ask? | Count of AI calls per run (3 = no re-ask) |

**Not measured: who actually wins the real fight.** A correct pick can come
from bad reasoning and a wrong pick from good reasoning, so it measures luck
rather than the quality of the analysis.

## Results

| Version | Valid | First try | Stat accuracy | Expected stats cited | Forbidden claims / run | Clean runs | Judge (1-5) |
|---|---|---|---|---|---|---|---|
| v1 | 10/10 | 100% | 1.0 | **0.775** | 0.0 | 100% | 4.70 |
| v2 | 10/10 | 100% | 1.0 | 0.658 | 0.1 | 90% | 4.73 |
| v3 | 10/10 | 100% | 1.0 | 0.667 | 0.0 | 100% | **4.93** |
| v4 | 10/10 | 70% | 1.0 | 0.767 | 0.0 | 100% | 4.53 |

The judge score broken into its three parts:

| Version | Grounded | Reasoning | Clarity | Avg seconds per matchup |
|---|---|---|---|---|
| v1 | 5.0 | 4.1 | 5.0 | 45 |
| v2 | 4.6 | 4.6 | 5.0 | 54 |
| v3 | 4.9 | **4.9** | 5.0 | 65 |
| v4 | 4.6 | 4.0 | 5.0 | 74 |

Full per-case table, including every predicted winner:
[`results/summary.md`](results/summary.md).

## Findings

1. **No version was best at everything, and the differences are small.**
   With 10 cases and one run each, a gap of 0.1 in "expected stats cited"
   is about one stat. The clearest results are the ones backed by a visible
   change in the analyses themselves (points 2, 3, and 5).

2. **v2's division information made the size gap count.** v1 never sees
   weight classes. In tc10 (a heavyweight against a bantamweight, a gap of
   more than 100 pounds), none of v1's four key factors is size: they are
   striking, takedown defense, wrestling volume, and cardio, and
   "heavyweight" appears only as a label in its summary. In tc01, v1 did
   list Pereira's height and reach advantage, but with no idea he competes
   three divisions higher, it still picked Makhachev, with high confidence.
   From v2 on, every version makes the size gap central in both cases. The
   judge's reasoning score rose from 4.1 (v1) to 4.6 (v2).

3. **v2's stat explanations fixed the defense-stat misread.** The mistake
   that motivated v2, reading a striking *defense* percentage as the
   opponent's accuracy, appeared 3 times in v1's output (tc01, tc08, tc09).
   For example, Makhachev's 61% striking defense became "61% opponent
   accuracy." It never appeared in v2, v3, or v4. The forbidden-claim check
   missed all three because it only reads the stat descriptions in
   key_stats; they were found by searching the full output text afterwards
   (see Limitations).

   One wording problem did show up in v3 and v4: the short description of
   takedown defense was often "Opponent takedown defense percentage" (10
   times), which sounds like the opponent's stat. Their full write-ups use
   the stat correctly (e.g. "a solid 80% takedown defense"), so it is a
   sloppy stock phrase rather than the backwards reading v1 made. v2 never
   used it. A likely cause is v3's temperature 0, which makes the model
   reuse the same wording every time.

4. **v3 scored best overall.** It had the highest judge score (4.93) and
   reasoning score (4.9), no forbidden claims, and every reply in the right
   shape on the first try. Strict schema mode and temperature 0 made it the
   most reliable version, at the cost of about 10 seconds per matchup.

5. **v4's evidence rule did not improve the analysis.** Requiring every key
   factor to cite stats brought "expected stats cited" back up (0.767), but
   the judge's reasoning score fell to 4.0, the lowest of all four. The
   judge's comments show why: forced to attach a number to every factor,
   the model sometimes attached the wrong one, for example a "reach
   advantage" that compared one fighter's reach with the other's height, or
   a 48% striking accuracy listed as "accurate striking." Every one of those
   numbers was correct, so the code checks passed it; only the judge caught
   that they didn't support the point. v4 was also the slowest version and
   the only one that needed re-asks (3 of 10 runs), because its larger
   schema is harder to fill correctly.

6. **v1 cited the most expected stats.** v1's profiles quote more stats
   than v2's and v3's (13.6 per matchup against 13.0 and 12.5), and the
   explanations added in v2 seem to have traded some numbers for words.
   Since the judge rated v1's reasoning lowest, quoting more stats did not
   mean using them better.

7. **Stat accuracy was 1.0 in every run of every version.** The model never
   quoted a wrong number, so this check could not tell the versions apart.
   The errors that remained were about *which* stat supports *which* point,
   which only the judge could see.

## Which version the app uses

**v3** is the default (`PIPELINE_VERSION=v3` in `.env.example`): best judge
score, no forbidden claims, and every reply right on the first try. v4's
extra rule cost speed and reliability without improving the reasoning.

## Limitations

- **One run per case and version.** v1 and v2 use temperature 0.2, so
  running them again could give somewhat different scores. Small
  differences between versions may be noise.
- **Keyword rules can misfire.** One "forbidden claim" (tc03, v2) is a
  false positive: a factor called "Striking efficiency vs volume" was
  credited to Makhachev, and the rule fired on the word "volume." But
  Makhachev really is the more accurate striker and absorbs far fewer
  strikes, so the analysis was right and the rule was too blunt.
- **The forbidden-claim check only reads part of the output.** Its
  defense-misread rule checks the one-line meaning given for each key stat,
  not the strengths, weaknesses, or key-factor text, so it scored v1 as
  clean while v1 made that exact mistake 3 times elsewhere. A rule that
  scans every text field would have caught them.
- **The judge is also an AI.** It can be wrong, and it's a smaller model than
  the one it grades. One of its own comments (tc07, v4) misreads which
  fighter has the better takedown defense. It's used for things code can't
  check, alongside the code checks rather than in place of them.
- **"Expected stats" are my labels.** Another person might pick different
  stats for a matchup.
- **ufc.com takedown accuracy is unusually low for some fighters**
  (Makhachev 15%, Dvalishvili 4%). The page's own landed and attempted counts
  match those numbers, so they were kept as-is to keep one source. The checks
  measure faithfulness to the data either way.
- **Free tier limits** (8,000 tokens a minute, 200,000 a day) meant the sweep
  ran over two days. The harness saves after every run and resumes where it
  stopped, so no run was repeated or lost.

## Conclusion

The pipeline improved from v1 to v3, and the improvement shows up where it
was aimed. Explaining the stats and giving the model each fighter's division
(v2) ended the defense-stat misreads and made huge size gaps count. Strict schema mode and
temperature 0 (v3) made it the most reliable and the best reasoned, with a
judge score of 4.93 out of 5. The last change, forcing every factor to cite
evidence (v4), made the output look better supported but reason worse, so
the app ships v3.

The evaluation's main lesson: once the model stopped getting numbers wrong,
the remaining mistakes were about how the numbers were *used*. Code checks
catch the first kind, and catching the second kind needs a judge.

## Reproducing

```bash
python -m eval.run_eval              # full sweep (resumes if stopped)
python -m eval.run_eval --summary    # score table
```

Raw results, one line per run with the full analysis: `eval/results/results.jsonl`.
