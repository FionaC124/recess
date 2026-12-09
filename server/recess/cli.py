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


def run_quiz() -> dict:
    """Ask the quiz in the terminal. Returns answers keyed by question id."""
    from .quiz import QUESTIONS

    print("Quick quiz so Recess can suggest things you'll like. Press Enter to skip optional questions.\n")
    answers: dict = {}
    for q in QUESTIONS:
        while True:
            print(q["question"] + ("" if q["required"] else " (optional)"))
            if q.get("hint"):
                print(f"  {q['hint']}")
            if q["type"] == "text":
                value = input("> ").strip()
                if value or not q["required"]:
                    answers[q["id"]] = value
                    break
                continue
            for i, opt in enumerate(q["options"], 1):
                print(f"  {i:>2}. {opt}")
            raw = input("> " if q["type"] == "single" else "> numbers, comma-separated: ").strip()
            if not raw and not q["required"]:
                break
            try:
                picks = [q["options"][int(n) - 1] for n in raw.replace(" ", "").split(",") if n]
            except (ValueError, IndexError):
                picks = []
            if picks and (q["type"] == "multi" or len(picks) == 1):
                answers[q["id"]] = picks if q["type"] == "multi" else picks[0]
                break
            print("  Please enter the number(s) from the list.")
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
        _print(_app().find(args.request, config=config))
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
