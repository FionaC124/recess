"""Command line: `recess auth | setup | sync | find | save | stats | serve | snapshot`."""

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


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="recess", description="Recess: find it, fit it, bring a friend.")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("auth", help="Sign in with Google (opens a browser)")
    s = sub.add_parser("setup", help="Set your city and preferences")
    s.add_argument("--city", required=True)
    s.add_argument("--timezone", required=True, help="IANA name, e.g. America/Los_Angeles")
    s.add_argument("--region")
    s.add_argument("--country", help="2-letter code, e.g. US")
    s.add_argument("--home-area")
    s.add_argument("--interests", help="comma-separated")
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
    elif args.cmd == "setup":
        interests = [i.strip() for i in args.interests.split(",")] if args.interests else None
        _print(_app().set_preferences(city=args.city, timezone=args.timezone, region=args.region,
                                      country=args.country, home_area=args.home_area, interests=interests))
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
