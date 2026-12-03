#!/usr/bin/env python3
"""Share referral codes on venues that allow them, without spamming.

Commands:
  list     Show your codes and when each was last posted where.
  plan     Dry run: show exactly what `post` would submit, and why anything is skipped.
  post     Submit the planned Reddit posts (asks before each one unless --yes).
  manual   Print ready-to-paste listings for sites without an API and open their pages.

Safety rails (on purpose, not optional):
  * Only venues listed in venues.json, and only Reddit venues marked rules_checked.
  * Per-venue, per-program cooldown (no reposting the same program too often).
  * Expired codes are never posted.
  * A minimum gap between posts and a cap on posts per run.
  * Every post is recorded in state.json so cooldowns survive restarts.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import webbrowser
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
CODES_FILE = HERE / "codes.json"
VENUES_FILE = HERE / "venues.json"
STATE_FILE = HERE / "state.json"


# ---------- storage ----------

def load_json(path: Path, default=None):
    if not path.exists():
        if default is not None:
            return default
        sys.exit(f"Missing {path.name}. See README.md (copy codes.example.json to codes.json).")
    with path.open() as f:
        return json.load(f)


def save_state(state: dict) -> None:
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2))
    tmp.replace(STATE_FILE)


def now() -> datetime:
    return datetime.now(timezone.utc)


def history_key(venue: str, program: str) -> str:
    return f"{venue}::{program.lower()}"


# ---------- planning ----------

def is_expired(code: dict) -> bool:
    exp = code.get("expires")
    return bool(exp) and date.fromisoformat(exp) < date.today()


def render(template: str, code: dict) -> str:
    return template.format(**{k: (v or "") for k, v in code.items()})


def post_body(code: dict) -> str:
    lines = [
        f"**{code['program']}** referral",
        "",
        f"Bonus: {code.get('bonus', '')}",
        f"Code: `{code['code']}`",
    ]
    if code.get("link"):
        lines.append(f"Link: {code['link']}")
    if code.get("expires"):
        lines.append(f"Expires: {code['expires']}")
    if code.get("notes"):
        lines += ["", code["notes"]]
    lines += ["", "Full disclosure: this is my referral, and I get a bonus if you use it."]
    return "\n".join(lines)


def build_plan(codes: list[dict], venues: dict, state: dict):
    """Return (planned, skipped). planned items are dicts; skipped are (label, reason)."""
    planned, skipped = [], []
    history = state.get("history", {})
    for v in venues.get("reddit", []):
        name = f"r/{v['subreddit']}"
        if not v.get("enabled"):
            skipped.append((name, "venue disabled"))
            continue
        if not v.get("rules_checked"):
            skipped.append((name, "rules_checked is false: read the subreddit rules first"))
            continue
        cooldown = timedelta(days=v.get("cooldown_days", 30))
        for c in codes:
            label = f"{name} / {c['program']}"
            if is_expired(c):
                skipped.append((label, f"code expired {c['expires']}"))
                continue
            last = history.get(history_key(name, c["program"]))
            if last:
                next_ok = datetime.fromisoformat(last) + cooldown
                if next_ok > now():
                    skipped.append((label, f"cooldown until {next_ok:%Y-%m-%d}"))
                    continue
            planned.append({
                "venue": name,
                "subreddit": v["subreddit"],
                "flair_text": v.get("flair_text"),
                "program": c["program"],
                "title": render(v.get("title_format", "[{program}] {bonus}"), c)[:300],
                "body": post_body(c),
            })
    max_posts = venues.get("global", {}).get("max_posts_per_run", 5)
    for p in planned[max_posts:]:
        skipped.append((f"{p['venue']} / {p['program']}", f"over max_posts_per_run ({max_posts})"))
    return planned[:max_posts], skipped


# ---------- reddit ----------

def reddit_client():
    try:
        import praw
    except ImportError:
        sys.exit("Posting needs PRAW: pip install -r requirements.txt")
    missing = [k for k in ("REDDIT_CLIENT_ID", "REDDIT_CLIENT_SECRET", "REDDIT_USERNAME", "REDDIT_PASSWORD")
               if not os.environ.get(k)]
    if missing:
        sys.exit(f"Set these environment variables first: {', '.join(missing)} (see README.md)")
    return praw.Reddit(
        client_id=os.environ["REDDIT_CLIENT_ID"],
        client_secret=os.environ["REDDIT_CLIENT_SECRET"],
        username=os.environ["REDDIT_USERNAME"],
        password=os.environ["REDDIT_PASSWORD"],
        user_agent=f"referral-sharer/1.0 by u/{os.environ['REDDIT_USERNAME']}",
    )


def pick_flair(subreddit, text: str | None):
    if not text:
        return None
    for f in subreddit.flair.link_templates.user_selectable():
        if f["flair_text"].lower() == text.lower():
            return f["flair_template_id"]
    print(f"  ! flair '{text}' not found on r/{subreddit.display_name}; posting without it")
    return None


# ---------- commands ----------

def cmd_list(codes, venues, state):
    history = state.get("history", {})
    for c in codes:
        status = "EXPIRED" if is_expired(c) else "active"
        print(f"{c['program']}  code={c['code']}  ({status})")
        for key, ts in history.items():
            venue, prog = key.split("::", 1)
            if prog == c["program"].lower():
                print(f"    last posted to {venue}: {ts[:10]}")


def print_plan(planned, skipped):
    if planned:
        print(f"Would post {len(planned)}:\n")
        for p in planned:
            print(f"--- {p['venue']} ---\nTitle: {p['title']}\n{p['body']}\n")
    else:
        print("Nothing to post right now.")
    if skipped:
        print("Skipped:")
        for label, reason in skipped:
            print(f"  - {label}: {reason}")


def cmd_plan(codes, venues, state):
    print_plan(*build_plan(codes, venues, state))


def cmd_post(codes, venues, state, assume_yes: bool):
    planned, skipped = build_plan(codes, venues, state)
    print_plan(planned, skipped)
    if not planned:
        return
    reddit = reddit_client()
    gap = venues.get("global", {}).get("min_minutes_between_posts", 10) * 60
    state.setdefault("history", {})
    state.setdefault("log", [])
    posted = 0
    for p in planned:
        if not assume_yes:
            ans = input(f"Post '{p['title']}' to {p['venue']}? [y/N/q] ").strip().lower()
            if ans == "q":
                break
            if ans != "y":
                continue
        if posted:
            print(f"  waiting {gap // 60} min before next post...")
            time.sleep(gap)
        sub = reddit.subreddit(p["subreddit"])
        try:
            submission = sub.submit(p["title"], selftext=p["body"],
                                    flair_id=pick_flair(sub, p["flair_text"]))
        except Exception as e:  # removed sub, missing flair requirement, rate limit, etc.
            print(f"  ! failed: {e}")
            continue
        ts = now().isoformat()
        state["history"][history_key(p["venue"], p["program"])] = ts
        state["log"].append({"time": ts, "venue": p["venue"], "program": p["program"],
                             "url": f"https://reddit.com{submission.permalink}"})
        save_state(state)
        posted += 1
        print(f"  posted: https://reddit.com{submission.permalink}")
    print(f"Done. {posted} posted.")


def cmd_manual(codes, venues, open_browser: bool):
    active = [c for c in codes if not is_expired(c)]
    for site in venues.get("manual", []):
        print(f"===== {site['name']} =====  {site['submit_url']}")
        if site.get("notes"):
            print(site["notes"])
        for c in active:
            print(f"\n[{c['program']}]\n{post_body(c)}")
        print()
        if open_browser:
            webbrowser.open(site["submit_url"])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    sub.add_parser("plan")
    p_post = sub.add_parser("post")
    p_post.add_argument("--yes", action="store_true", help="don't ask before each post")
    p_man = sub.add_parser("manual")
    p_man.add_argument("--open", action="store_true", help="open each site's page in a browser")
    args = ap.parse_args()

    codes = load_json(CODES_FILE)["codes"]
    venues = load_json(VENUES_FILE)
    state = load_json(STATE_FILE, default={})

    if args.cmd == "list":
        cmd_list(codes, venues, state)
    elif args.cmd == "plan":
        cmd_plan(codes, venues, state)
    elif args.cmd == "post":
        cmd_post(codes, venues, state, args.yes)
    elif args.cmd == "manual":
        cmd_manual(codes, venues, args.open)


if __name__ == "__main__":
    main()
