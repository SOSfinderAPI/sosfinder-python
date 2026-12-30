"""The ``sosfinder`` command."""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any, List, Optional, Sequence

from .client import DEFAULT_BASE_URL, SOSfinder, __version__
from .errors import SOSfinderError


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _parser().parse_args(argv)
    client = SOSfinder(base_url=os.environ.get("SOS_BASE_URL", DEFAULT_BASE_URL))
    try:
        result = args.call(client, args)
    except SOSfinderError as err:
        print(f"error: {err}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print("\n".join(args.show(result)))
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sosfinder",
        description="US business records, UCC liens, sanctions screening and KYB.",
        epilog="Set SOS_API_KEY first. Get a key: https://www.sosfinder.com/signup",
    )
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True, metavar="command")

    def add(name: str, help: str, call: Any, show: Any) -> argparse.ArgumentParser:
        sub = commands.add_parser(name, help=help, description=help)
        sub.add_argument("--json", action="store_true", help="print the API's full answer")
        sub.set_defaults(call=call, show=show)
        return sub

    sub = add(
        "search",
        "search a state's business registry (1 credit)",
        lambda c, a: c.search(a.state, a.name, by=a.by),
        _show_search,
    )
    sub.add_argument("state", help="two-letter code, e.g. CO")
    sub.add_argument("name", help="business name, or an ID with --by")
    sub.add_argument("--by", default="name", help="the state's ID field, e.g. entityId")

    sub = add(
        "ucc",
        "search UCC liens (1 credit)",
        lambda c, a: c.search_ucc(
            a.state, a.value, by=a.by, include_lapsed=a.lapsed, limit=a.limit
        ),
        _show_ucc,
    )
    sub.add_argument("state", help="two-letter code, e.g. CO")
    sub.add_argument("value", help="debtor, secured party or file number")
    sub.add_argument("--by", default="debtor", choices=["debtor", "securedParty", "fileNumber"])
    sub.add_argument("--lapsed", action="store_true", help="include lapsed filings")
    sub.add_argument("--limit", type=int, default=25)

    sub = add(
        "screen",
        "screen a name against sanctions lists (1 credit)",
        lambda c, a: c.screen_sanctions(a.name, type=a.type, min_score=a.min_score),
        _show_screen,
    )
    sub.add_argument("name")
    sub.add_argument("--type", choices=["any", "entity", "individual", "vessel", "aircraft"])
    sub.add_argument("--min-score", type=float, help="0.7 to 1, default 0.85")

    sub = add(
        "kyb",
        "run a KYB report (5 or 8 credits)",
        lambda c, a: c.verify_business(a.name, a.state, address=a.address, people=a.person),
        _show_kyb,
    )
    sub.add_argument("state", help="state of formation, e.g. CO")
    sub.add_argument("name", help="legal business name")
    sub.add_argument("--address", help="address to compare with the state's record")
    sub.add_argument("--person", action="append", help="owner or officer to confirm; repeatable")

    add("usage", "show your plan and credits (free)", lambda c, a: c.usage(), _show_usage)
    add("states", "list states with UCC search (free)", lambda c, a: c.ucc_states(), _show_states)
    return parser


def _rows(pairs: Any) -> List[str]:
    return [f"  {label:<18}{value}" for label, value in pairs if value]


def _failure(data: Any) -> Optional[List[str]]:
    if data.get("blocked"):
        return ["The state's site didn't answer. You weren't charged; try again shortly."]
    if not data.get("success"):
        return [data.get("error") or "No match."]
    return None


def _show_search(data: Any) -> List[str]:
    best = data.get("bestMatch")
    failure = _failure(data)
    if failure or not best:
        return failure or ["No match."]
    lines = [best["name"]]
    lines += _rows(
        [
            ("Status", best.get("status")),
            ("Type", best.get("entityType")),
            ("ID", best.get("entityId")),
            ("Formed", best.get("formationDate")),
            ("Jurisdiction", best.get("jurisdiction")),
            ("Registered agent", best.get("registeredAgentName")),
            ("Principal office", best.get("principalOfficeAddress")),
            ("Source", best.get("sosUrl")),
        ]
    )
    others = [r["name"] for r in (data.get("results") or [])[1:6]]
    if others:
        lines += ["", "Similar names: " + "; ".join(others)]
    return lines


def _show_ucc(data: Any) -> List[str]:
    failure = _failure(data)
    if failure:
        return failure
    more = f" of {data['total']}" if data.get("truncated") else ""
    lines = [f"{data['count']}{more} lien(s) in {data['stateName']}"]
    for lien in data["results"]:
        parties = dict.fromkeys(p["name"] for p in lien.get("securedParties") or [])
        lines += ["", f"{lien['fileNumber']}  {lien.get('status') or ''}".rstrip()]
        lines += _rows(
            [
                ("Type", lien.get("filingType")),
                ("Filed", lien.get("filingDate")),
                ("Lapses", lien.get("lapseDate")),
                ("Secured party", "; ".join(parties)),
            ]
        )
    return lines


def _show_screen(data: Any) -> List[str]:
    lines = []
    if not data.get("complete", True):
        missing = ", ".join(data.get("unavailableLists") or [])
        lines += [f"INCOMPLETE: these lists couldn't be loaded: {missing}. Run it again.", ""]
    hits = data.get("results") or []
    lines.append(f"{len(hits)} potential match(es)")
    for hit in hits:
        programs = ", ".join(hit.get("programs") or [])
        lines.append(f"  {hit['score']:.2f}  {hit['list']:<7}{hit['name']}  {programs}".rstrip())
    return lines


def _show_kyb(data: Any) -> List[str]:
    summary = data["summary"]
    lines = [summary["status"].upper()]
    lines += [f"  - {reason}" for reason in summary.get("reasons") or []]
    lines.append("")
    lines += [f"  {t['status']:<9}{t['key']:<22}{t['message']}" for t in data["tasks"]]
    return lines


def _show_usage(data: Any) -> List[str]:
    credits = data["credits"]
    return [f"{data['plan']['name']}: {credits['remaining']} of {credits['total']} credits left"]


def _show_states(data: Any) -> List[str]:
    return [f"{s['state']}  {s['stateName']:<16}{', '.join(s['searchBy'])}" for s in data["states"]]


if __name__ == "__main__":
    raise SystemExit(main())
