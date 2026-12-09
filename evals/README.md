# Recess evals

Two rules: **cases come only from real data** (your own snapshot), and **inputs are frozen** (snapshot
database + a fixed calendar per case), so a score change means the code changed, not the data.

## Search eval (the headline number)

1. Use Recess for a week or two so the index fills up, then freeze it: `recess snapshot`
2. Browse what's in it: `python evals/run_search_eval.py --list`
3. Write 20 cases in `evals/search_cases.jsonl`, one JSON object per line:

```json
{"id": "free-sat-afternoon", "request": "something free Saturday afternoon",
 "now": "2026-12-10T09:00:00-06:00",
 "busy": [{"start": "2026-12-12T10:00:00-06:00", "end": "2026-12-12T12:00:00-06:00", "title": "Brunch"}],
 "correct": ["<event id>", "<event id>"],
 "must_not": ["<id of a paid event>", "<id of a Saturday-morning event>"]}
```

Mix them: date words ("this weekend", "Friday night"), budgets, free, neighborhoods, vibes
("outdoorsy", "low-key"), every kind (a deal, a class, a movie), open requests that rely on the quiz
profile ("something fun Saturday"), and at least 5 cases where the calendar should rule something out.

4. Run: `python evals/run_search_eval.py`. Each pipeline step is scored separately:

| setup | what's on |
|---|---|
| baseline | keyword search over the next 7 days |
| +parse | Claude turns the request into date / price / time / area filters |
| +calendar | events clashing with busy time are dropped |
| full | Claude reranks the final picks |

**Scores:** `hit@3` = % of cases with a correct event in the top 3. `constraint violations` = results that
were on the must-not list or clash with the case's busy time (should be 0).

Results are saved to `evals/results/` (not committed: they contain your event data).
Web search is off by default because live results change; `--web` runs it and should be reported separately.

## Planned (week 4)
- **Event check:** precision/recall of the Promotions filter on ~40 hand-labeled real emails.
- **Extraction:** field accuracy (date, time, price, venue) on 10 hand-labeled real emails.
