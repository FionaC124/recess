"""Command line: `recess auth | quiz | sync | find | save | stats | serve | snapshot`."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from .config import load_settings
from .search.pipeline import PipelineConfig


def _app(surface: str = "cli"):
    from .llm import ClaudeLLM
    from .service import Recess
    from .store import Store

    settings = load_settings()
    return Recess(settings, Store(settings.db_path), ClaudeLLM(settings.model), settings.user_id,
                  surface=surface)


def _print(data) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False, default=str))


def _progress():
    """Print what's happening, with elapsed seconds, so a long search never looks frozen."""
    import time
    start = time.monotonic()

    def report(msg: str) -> None:
        end = "." if msg == "Done" else "..."
        print(f"  [{time.monotonic() - start:4.0f}s] {msg}{end}", file=sys.stderr, flush=True)
    return report


def _when(r: dict) -> str:
    from datetime import date, time
    d = date.fromisoformat(r["start_date"]).strftime("%a %b %-d")
    if r.get("end_date") and r["end_date"] != r["start_date"]:
        d += " to " + date.fromisoformat(r["end_date"]).strftime("%a %b %-d")
    if r.get("start_time"):
        d += ", " + time.fromisoformat(r["start_time"]).strftime("%-I:%M%p").replace(":00", "").lower()
    return d


def _price(r: dict) -> str | None:
    if r.get("is_free") or r.get("price_min") == 0:
        return "free"
    if r.get("price_min") is not None:
        hi = r.get("price_max")
        return f"${r['price_min']:g}" + (f"-${hi:g}" if hi and hi != r["price_min"] else "")
    return None


def print_results(out: dict) -> None:
    """Human-readable search results."""
    if out.get("needs_quiz"):
        print("Take the quiz first: recess quiz")
        return
    for w in out.get("warnings", []):
        print(f"! {w}")
    if out.get("free_time"):
        print("Your free time: " + "; ".join(out["free_time"]))
    print()
    if not out["results"]:
        print("No results.")
    for i, r in enumerate(out["results"], 1):
        kind = "" if r.get("kind", "event") == "event" else f"[{r['kind']}] "
        print(f"{i}. {kind}{r['title']}" + (f" ({r['brand']})" if r.get("brand") else ""))
        details = [_when(r), r.get("venue"), r.get("neighborhood"), _price(r)]
        print("   " + " · ".join(d for d in details if d))
        print(f"   Why: {r['why']}")
        if r.get("url"):
            print(f"   {r['url']}")
        print(f"   from {r.get('source_type')}" + (f" ({r['source_name']})" if r.get("source_name") else "")
              + f" · id {r['id']}")
        print()
    for s in out.get("skipped_because_busy", []):
        print(f"Skipped {s['title']}: you're busy with {s['busy_with']}")
    src = out.get("sources", {})
    print(f"Searched {src.get('index', 0)} saved items + {src.get('web', 0)} new from the web.")


def run_quiz() -> dict:
    """Ask the quiz in the terminal. Returns answers keyed by question id."""
    from .quiz import QUESTIONS, QuizError, validate_answer

    print("Quick quiz so Recess can suggest things you'll like. Press Enter to skip optional questions.\n")
    answers: dict = {}
    for q in QUESTIONS:
        while True:
            print(q["question"] + ("" if q["required"] else " (optional)"))
            if q.get("hint"):
                print(f"  {q['hint']}")
            for i, opt in enumerate(q.get("options", []), 1):
                print(f"  {i:>2}. {opt}")
            prompt = "> numbers, comma-separated: " if q["type"] == "multi" else "> "
            raw = input(prompt).strip()
            value: object = raw
            if q["type"] != "text" and raw:
                numbers = raw.replace(" ", "").split(",")
                if all(n.isdigit() and 1 <= int(n) <= len(q["options"]) for n in numbers):
                    picks = [q["options"][int(n) - 1] for n in numbers]
                    value = picks if q["type"] == "multi" else (picks[0] if len(picks) == 1 else None)
                elif not q.get("allow_other"):
                    value = None
            if value is None:
                print("  Please enter the number(s) from the list.")
                continue
            try:
                cleaned = validate_answer(q["id"], value)  # checked now, so a typo never loses earlier answers
            except QuizError as exc:
                print(f"  {str(exc).split(': ', 1)[-1]}")
                continue
            if cleaned is not None:
                answers[q["id"]] = value
            break
        print()
    return answers


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="recess", description="Recess: find it, fit it, bring a friend.")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("auth", help="Sign in with Google (opens a browser)")
    q = sub.add_parser("quiz", help="Take the quiz about your interests (needed before recommendations)")
    q.add_argument("--region", help="state or region, e.g. CA (helps web search)")
    q.add_argument("--country", help="2-letter code, e.g. US (helps web search)")
    sy = sub.add_parser("sync", help="Import event emails from Gmail")
    sy.add_argument("--days", type=int, default=30)
    f = sub.add_parser("find", help="Find things to do")
    f.add_argument("request")
    for step in ("parse", "calendar", "web", "rerank"):
        f.add_argument(f"--no-{step}", action="store_true", help=f"skip the {step} step")
    f.add_argument("--json", action="store_true", help="print the raw result (what Claude receives)")
    sv = sub.add_parser("save", help="Save the event on a web page")
    sv.add_argument("url")
    sub.add_parser("stats", help="Event counts and usage")
    sub.add_parser("serve", help="Run the MCP server over stdio (for Claude Code / Claude Desktop)")
    sn = sub.add_parser("snapshot", help="Freeze a copy of your events database for evals")
    sn.add_argument("--out", default="evals/snapshot.db")
    args = p.parse_args(argv)

    if args.cmd == "auth":
        from .google_auth import account_email, services, sign_in
        settings = load_settings()
        creds = sign_in(settings)
        print(f"Signed in as {account_email(services(creds)['gmail'])}")
    elif args.cmd == "quiz":
        from .quiz import QuizError
        app = _app()
        try:
            result = app.save_quiz(run_quiz())
        except (EOFError, KeyboardInterrupt):
            sys.exit("\nQuiz stopped; nothing saved. Run `recess quiz` to start again.")
        except QuizError as exc:
            sys.exit(f"Couldn't save the quiz: {exc}")
        if args.region or args.country:
            app.set_preferences(region=args.region, country=args.country)
        print("Saved. Here's your profile:\n")
        print(result["profile"])
    elif args.cmd == "sync":
        _print(_app().sync(args.days))
    elif args.cmd == "find":
        config = PipelineConfig(parse=not args.no_parse, calendar=not args.no_calendar,
                                web=not args.no_web, rerank=not args.no_rerank)
        report = _progress()
        out = _app().find(args.request, config=config, progress=report)
        report("Done")
        _print(out) if args.json else print_results(out)
    elif args.cmd == "save":
        _print(_app().save_url(args.url))
    elif args.cmd == "stats":
        _print(_app().stats())
    elif args.cmd == "serve":
        from .mcp_server import create_server
        create_server(_app(surface="mcp")).run("stdio")
    elif args.cmd == "snapshot":
        settings = load_settings()
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(settings.db_path, out)
        print(f"Snapshot written to {out}", file=sys.stderr)


if __name__ == "__main__":
    main()
