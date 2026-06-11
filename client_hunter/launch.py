#!/usr/bin/env python3
"""
ORION Client Hunter — CLI entry point.
======================================
Runs the full flow and drops into an interactive approval session.

    python -m client_hunter.launch                  # analyse the active workspace
    python -m client_hunter.launch --path ~/proj    # analyse a specific project
    python -m client_hunter.launch --report         # just print the weekly report

In the session:
    send #4 / send top 5 / send 1,3,5    approve outreach (logs + shows message)
    skip #2                              exclude a prospect
    show #4                              full dossier for a prospect
    followups                            draft any due follow-ups
    report                               analytics + learning summary
    reply #4 / meeting #4                update CRM after a real conversation
    quit
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from client_hunter.orchestrator import ClientHunter, Campaign
from client_hunter import llm


# ── presentation ────────────────────────────────────────────────────

def print_campaign(campaign: Campaign) -> None:
    r = campaign.report
    print("\n" + "═" * 70)
    print(f"  PROJECT: {r.name}    [{r.industry}]    (analysis: {r.source})")
    print("═" * 70)
    print(f"  {r.one_sentence}")
    if r.icp.roles:
        print(f"  ICP roles: {', '.join(r.icp.roles)}")
    print(f"  Pains targeted: {', '.join(p.text for p in campaign.pains.pains[:4])}")
    print(f"\n  TOP {len(campaign.shortlist)} PROSPECTS (ranked by buying intent)")
    print("  " + "-" * 66)
    for e in campaign.shortlist:
        p = e.prospect
        dm = " ⭐DM" if p.is_decision_maker else ""
        print(f"  #{e.rank:<2} {p.score:5.1f}  {(p.name or p.handle)[:24]:24} "
              f"{p.platform:11} {p.intent.value.upper():7}{dm}")
        why = e.dossier.get("why_matched", "")
        print(f"       └ {why[:80]}")
    print("  " + "-" * 66)
    print("  Type 'send #N', 'send top 5', 'skip #N', 'show #N', "
          "'followups', 'report', 'quit'.\n")


def print_dossier(entry) -> None:
    d = entry.dossier
    print("\n" + "─" * 66)
    print(f"  #{entry.rank}  {d['name']}  ({d['role']}) — {d['platform']}")
    print("─" * 66)
    print(f"  Score: {d['score']}   Intent: {d['intent']}   "
          f"Decision-maker: {d['is_decision_maker']}")
    print(f"  Summary: {d['profile_summary']}")
    print(f"  Why matched: {d['why_matched']}")
    print(f"  Buying signals: {', '.join(d['buying_signals'])}")
    print(f"  Approach: {d['recommended_approach']}")
    print(f"  Risks: {'; '.join(d['risk_factors'])}")
    if d.get("evidence_urls"):
        print(f"  Evidence: {d['evidence_urls'][0]}")
    msg = entry.outreach.primary()
    print(f"\n  DRAFT ({entry.outreach.primary_channel}):")
    if msg.subject:
        print(f"    Subject: {msg.subject}")
    for line in msg.body.splitlines():
        print(f"    {line}")
    print("─" * 66 + "\n")


def print_send_result(res) -> None:
    print("\n  " + res.note)
    for s in res.sent:
        print(f"  ✅ Logged outreach to #{s['rank']} {s['handle']} via {s['channel']}.")
        print(f"     → Open {s['url'] or '(profile)'} and post this message:")
        for line in s["body"].splitlines():
            print(f"       {line}")
    for b in res.blocked:
        print(f"  ⛔ #{b['rank']} {b['handle']} skipped — {b['reason']}.")
    for s in res.skipped:
        print(f"  ⏭️  #{s['rank']} {s['handle']} skipped.")
    print()


# ── interactive session ─────────────────────────────────────────────

def repl(hunter: ClientHunter, campaign: Campaign) -> None:
    by_rank = {e.rank: e for e in campaign.shortlist}
    while True:
        try:
            cmd = input("client-hunter> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not cmd:
            continue
        low = cmd.lower()
        if low in ("quit", "exit", "q"):
            break
        elif low.startswith("show"):
            import re
            m = re.search(r"\d+", low)
            if m and int(m.group()) in by_rank:
                print_dossier(by_rank[int(m.group())])
            else:
                print("  Usage: show #N")
        elif low in ("followups", "follow ups", "follow-ups"):
            items = hunter.send_followups()
            if not items:
                print("  No follow-ups due right now.")
            for it in items:
                print(f"  → #{it.sequence} {it.kind} for {it.name} ({it.reason})")
                print(f"     {it.body}")
        elif low == "report":
            print(hunter.weekly_report())
        elif low.startswith("reply"):
            import re
            m = re.search(r"\d+", low)
            if m and hunter.mark_reply(int(m.group())):
                print(f"  Marked #{m.group()} as replied.")
        elif low.startswith("meeting"):
            import re
            m = re.search(r"\d+", low)
            if m and hunter.mark_meeting(int(m.group())):
                print(f"  Marked #{m.group()} as meeting booked. 🎉")
        else:
            print_send_result(hunter.approve(cmd))


def main():
    ap = argparse.ArgumentParser(description="ORION Client Hunter")
    ap.add_argument("--path", help="Project path (default: active VS Code workspace)")
    ap.add_argument("--top", type=int, default=20, help="Shortlist size")
    ap.add_argument("--report", action="store_true", help="Print weekly report and exit")
    ap.add_argument("--ui", action="store_true", help="Open the desktop UI instead of the CLI")
    ap.add_argument("--no-interactive", action="store_true")
    args = ap.parse_args()

    if args.ui:
        # Delegate to the desktop launcher (premium PyQt6 window).
        from client_hunter.ui.launch import main as ui_main
        sys.argv = [sys.argv[0]] + (["--path", args.path] if args.path else [])
        return ui_main()

    hunter = ClientHunter()
    if args.report:
        print(hunter.weekly_report())
        return

    print(f"  LLM: {'on (' + 'groq' + ')' if llm.available() else 'off (heuristic mode)'}")
    print("  Detecting active workspace and analysing… (this can take a moment)")
    campaign = hunter.find_clients(workspace_path=args.path, top_n=args.top)
    print_campaign(campaign)
    if not args.no_interactive:
        repl(hunter, campaign)


if __name__ == "__main__":
    main()
