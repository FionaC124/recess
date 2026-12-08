"""Search eval: how often does Recess put a right answer in the top 3, without breaking constraints?

Runs every case against a frozen snapshot of your real events (evals/snapshot.db) with a frozen
calendar per case, once per pipeline setup, so you can see what each step adds:

  baseline   keyword search only, next 7 days
  +parse     Claude turns the request into filters
  +calendar  drop events that clash with the case's busy blocks
  +rerank    Claude picks and orders the final 5        (= full pipeline, web off)

Usage:
  python evals/run_search_eval.py --list            # browse snapshot events to write cases
  python evals/run_search_eval.py                    # run all setups
  python evals/run_search_eval.py --only full --web  # include live web search (results drift)
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "server"))

from recess.config import Settings  # noqa: E402
from recess.google_calendar import Busy, FixedCalendar, conflicts  # noqa: E402
from recess.llm import ClaudeLLM  # noqa: E402
from recess.search.pipeline import PipelineConfig  # noqa: E402
from recess.service import Recess  # noqa: E402
from recess.store import Store  # noqa: E402

SETUPS = {
    "baseline": PipelineConfig(parse=False, calendar=False, web=False, rerank=False),
    "+parse": PipelineConfig(parse=True, calendar=False, web=False, rerank=False),
    "+calendar": PipelineConfig(parse=True, calendar=True, web=False, rerank=False),
    "full": PipelineConfig(parse=True, calendar=True, web=False, rerank=True),
}


def load_cases(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip() and not line.startswith("//")]


def run(args) -> None:
    import os
    snapshot = Path(args.snapshot)
    if not snapshot.exists():
        sys.exit(f"No snapshot at {snapshot}. Run: recess snapshot")
    work = Path(tempfile.mkdtemp()) / "eval.db"
    shutil.copyfile(snapshot, work)  # never modify the frozen snapshot
    store = Store(work)
    user_id = args.user
    model = os.environ.get("RECESS_MODEL", "claude-opus-5-5")
    settings = Settings(home=work.parent, model=model, user_id=user_id)

    if args.list:
        for r in store.db.execute("SELECT id, start_date, start_time, title, venue, price_min, is_free FROM events "
                                  "WHERE user_id = ? ORDER BY start_date, start_time", (user_id,)):
            print(dict(r))
        return

    cases = load_cases(Path(args.cases))
    llm = ClaudeLLM(model)
    setups = {k: v for k, v in SETUPS.items() if not args.only or k == args.only}
    if args.web:
        setups = {k: PipelineConfig(**{**v.__dict__, "web": True}) for k, v in setups.items()}
    prefs = store.get_preferences(user_id)
    report = {"run_at": datetime.now().isoformat(timespec="seconds"), "model": model, "web": args.web,
              "n_cases": len(cases), "setups": {}}

    for name, config in setups.items():
        hits = violations = 0
        rows = []
        for case in cases:
            now = datetime.fromisoformat(case["now"])
            busy = [Busy(datetime.fromisoformat(b["start"]), datetime.fromisoformat(b["end"]), b.get("title", "busy"))
                    for b in case.get("busy", [])]
            app = Recess(settings, store, llm, user_id, google={}, surface="eval")
            app.now = lambda now=now: now
            out = app.find(case["request"], calendar=FixedCalendar(busy), config=config)
            ids = [r["id"] for r in out.get("results", [])]
            hit = bool(set(ids[:3]) & set(case["correct"]))
            bad = [i for i in ids if i in set(case.get("must_not", []))]
            bad += [i for i in ids if busy and conflicts(store.get_event(user_id, i), busy, prefs.timezone, 0)]
            hits += hit
            violations += len(set(bad))
            rows.append({"id": case["id"], "hit@3": hit, "violations": sorted(set(bad)), "returned": ids})
        report["setups"][name] = {"hit@3": round(100 * hits / len(cases), 1), "violations": violations, "cases": rows}
        print(f"{name:10s}  hit@3 {100 * hits / len(cases):5.1f}%   constraint violations {violations}")

    out_dir = ROOT / "results"
    out_dir.mkdir(exist_ok=True)
    out = out_dir / f"search_{datetime.now():%Y%m%d_%H%M%S}.json"
    out.write_text(json.dumps(report, indent=2))
    print(f"Saved {out}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--snapshot", default=str(ROOT / "snapshot.db"))
    p.add_argument("--cases", default=str(ROOT / "search_cases.jsonl"))
    p.add_argument("--user", default="local")
    p.add_argument("--only", choices=list(SETUPS))
    p.add_argument("--web", action="store_true")
    p.add_argument("--list", action="store_true")
    run(p.parse_args())
