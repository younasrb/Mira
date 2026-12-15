"""
actions/linkedin_engage.py — auto-like + auto-comment on connections' LinkedIn
feed posts.

HOW IT WORKS
    Reuses actions.browser_control's persistent browser session (so it rides
    the SAME logged-in profile the rest of the app already opens — no separate
    login flow). It scrolls the LinkedIn feed, finds posts it hasn't touched
    yet, likes them, and — for "comment" / "engage" actions — asks the local
    LLM (core/llm_client.call_llm_text) to draft a short, specific comment
    based on the post's own text.

SAFETY / ToS NOTE (read this before wiring it up)
    LinkedIn's Terms of Service prohibit automated liking/commenting and they
    actively detect it; heavy use WILL risk a warning or account restriction.
    This file is built to be conservative by default:
      - dry_run defaults to True: it reports what it WOULD do (post author,
        snippet, drafted comment) without clicking anything, so you can
        review before turning it loose.
      - max_posts is capped at 15 per call.
      - Daily caps (rolling 24h, across ALL runs, not just one call): 25
        likes, 10 comments, 10 connection requests by default — but these
        are YOURS to set. Pass like_cap / comment_cap / connect_cap in the
        call to raise or lower them (e.g. "today do up to 15 likes"). A hard
        ceiling (100 / 40 / 30) still applies underneath so a typo can't turn
        into a same-day ban.
      - Checkpoint detection: before AND during a run, if LinkedIn shows a
        security checkpoint / CAPTCHA / "unusual activity" wall, everything
        stops immediately rather than clicking through it.
      - Selector-failure detection: if the feed can't be read at all (as
        opposed to genuinely having nothing new), it says so plainly instead
        of silently reporting "no posts" — that distinction matters because
        LinkedIn periodically changes its page structure.
      - Random human-like delays between every action.
      - Already-engaged posts are remembered in memory/linkedin_seen.json so
        the same post is never re-liked / re-commented on a later run.
    None of this makes automation "safe" in an absolute sense — it only
    keeps volume low and stops fast when something looks wrong. Recommended:
    run with dry_run=True first, review the drafted comments, then re-run
    with dry_run=False only once you're comfortable.

REPORTS
    Every run (dry or real) is logged to memory/linkedin_engagement_log.json.
    Call this action with action="report" (optionally days=N, default 7) to
    get a readable summary — totals, real vs dry-run counts, a per-day
    breakdown, and your most-engaged connections — which is also saved as a
    .md file under memory/linkedin_reports/.

INTEGRATION
    Drop this file in actions/. core/action_loader.py auto-discovers it via
    the module-level TOOL dict, exactly like every other action.
"""
from __future__ import annotations

import json
import random
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

try:
    from actions.browser_control import _registry as _browser_registry
except Exception:
    _browser_registry = None

try:
    from core.llm_client import call_llm_text
except Exception:
    call_llm_text = None

try:
    from core import confirm as _confirm
except Exception:
    _confirm = None


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


_SEEN_PATH   = _base_dir() / "memory" / "linkedin_seen.json"
_LOG_PATH    = _base_dir() / "memory" / "linkedin_engagement_log.json"
_REPORTS_DIR = _base_dir() / "memory" / "linkedin_reports"
_MAX_POSTS_HARD_CAP = 15

# Rolling 24h caps on REAL (non-dry-run) actions. These are DEFAULTS, not
# fixed — pass like_cap / comment_cap / connect_cap in the call to set your
# own numbers. _HARD_CEILING is the one thing that can't be overridden: a
# sanity rail so a typo (like "500") can't turn into a same-day ban.
_DAILY_CAP_LIKES    = 25
_DAILY_CAP_COMMENTS = 10
_DAILY_CAP_CONNECTS = 10
_HARD_CEILING_LIKES    = 100
_HARD_CEILING_COMMENTS = 40
_HARD_CEILING_CONNECTS = 30

# Text/URL fragments that mean LinkedIn has put up a security checkpoint,
# CAPTCHA, or "unusual activity" wall. If any of these show up, stop
# immediately — continuing to click through a challenge page is exactly how
# automation gets an account restricted.
_CHECKPOINT_MARKERS = (
    "checkpoint/challenge", "/checkpoint/", "authwall",
    "unusual activity", "let's do a quick security check",
    "verify you're a human", "we've restricted",
)
_COMMENT_SYSTEM_PROMPT = (
    "You write a single concise, professional LinkedIn comment reacting to "
    "the post text you're given. Mature, thoughtful, industry-appropriate "
    "tone — the way an experienced professional would respond, not a "
    "casual social-media reply. Add a relevant insight, a point of "
    "agreement with reasoning, or a genuine question — never just praise. "
    "1-2 sentences. No slang, no emojis, no hashtags, no exclamation-point "
    "enthusiasm, no generic phrases like 'Great post!' or 'Congrats!' on "
    "their own — always reference something concrete from the post. "
    "Return ONLY the comment text, nothing else."
)


def _load_seen() -> set[str]:
    try:
        return set(json.loads(_SEEN_PATH.read_text(encoding="utf-8")))
    except Exception:
        return set()


def _save_seen(seen: set[str]) -> None:
    try:
        _SEEN_PATH.parent.mkdir(parents=True, exist_ok=True)
        _SEEN_PATH.write_text(json.dumps(sorted(seen)), encoding="utf-8")
    except Exception as e:
        print(f"[LinkedInEngage] Could not save seen-posts file: {e}")


def _human_delay(a: float = 3.0, b: float = 9.0) -> None:
    time.sleep(random.uniform(a, b))


def _load_log() -> list[dict]:
    try:
        return json.loads(_LOG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return []


def _log_event(author: str, snippet: str, liked: bool, commented: bool,
               comment: str, dry_run: bool) -> None:
    """Appends one engagement event — every run, dry or real, gets logged so
    the report action always has full history to summarise."""
    try:
        log = _load_log()
        log.append({
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "author":    author,
            "snippet":   snippet,
            "liked":     liked,
            "commented": commented,
            "comment":   comment,
            "dry_run":   dry_run,
        })
        _LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        _LOG_PATH.write_text(json.dumps(log, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as e:
        print(f"[LinkedInEngage] Could not write log: {e}")


def _build_report(days: int = 7) -> tuple[str, str]:
    """Returns (report_text, saved_file_path). Summarises the last `days`
    days of the engagement log: totals, real vs dry-run, per-day breakdown,
    and the most-engaged authors."""
    log = _load_log()
    if not log:
        return "No LinkedIn engagement history yet — run linkedin_engage at least once first.", ""

    cutoff = datetime.now() - timedelta(days=days)
    recent = [e for e in log if _parse_ts(e["timestamp"]) >= cutoff]
    if not recent:
        recent = log  # fall back to full history if nothing in the window

    total       = len(recent)
    real        = [e for e in recent if not e.get("dry_run")]
    dry         = [e for e in recent if e.get("dry_run")]
    likes_real  = sum(1 for e in real if e.get("liked"))
    comments_real = sum(1 for e in real if e.get("commented"))

    per_day: dict[str, int] = {}
    per_author: dict[str, int] = {}
    for e in recent:
        day = e["timestamp"][:10]
        per_day[day] = per_day.get(day, 0) + 1
        per_author[e.get("author", "Unknown")] = per_author.get(e.get("author", "Unknown"), 0) + 1

    top_authors = sorted(per_author.items(), key=lambda kv: -kv[1])[:5]

    lines = [
        f"LinkedIn Engagement Report — last {days} day(s)",
        f"Generated: {datetime.now().isoformat(timespec='seconds')}",
        "",
        f"Total posts reviewed: {total}",
        f"  • Actually liked:    {likes_real}",
        f"  • Actually commented: {comments_real}",
        f"  • Dry-run only:      {len(dry)}",
        "",
        "By day:",
    ]
    for day in sorted(per_day):
        lines.append(f"  {day}: {per_day[day]} post(s)")
    lines.append("")
    lines.append("Most-engaged connections:")
    for author, count in top_authors:
        lines.append(f"  • {author}: {count} post(s)")

    if dry:
        lines.append("")
        lines.append("NOTE: some entries were dry runs (nothing actually posted).")

    report_text = "\n".join(lines)

    saved_path = ""
    try:
        _REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        fname = f"report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
        saved_path = str(_REPORTS_DIR / fname)
        Path(saved_path).write_text(report_text, encoding="utf-8")
    except Exception as e:
        print(f"[LinkedInEngage] Could not save report file: {e}")

    return report_text, saved_path


def _parse_ts(ts: str) -> datetime:
    try:
        return datetime.fromisoformat(ts)
    except Exception:
        return datetime.min


def _count_today(kind: str) -> int:
    """Counts real (non-dry-run) actions of one kind in the last 24h from the
    log. kind is 'liked', 'commented', or 'connect' (matched against the
    CONNECT_REQUEST marker in the comment field)."""
    cutoff = datetime.now() - timedelta(hours=24)
    n = 0
    for e in _load_log():
        if e.get("dry_run"):
            continue
        if _parse_ts(e.get("timestamp", "")) < cutoff:
            continue
        if kind == "connect":
            if str(e.get("comment", "")).startswith("CONNECT_REQUEST:"):
                n += 1
        elif e.get(kind):
            n += 1
    return n


def _quota_left(kind: str, cap: int) -> int:
    return max(0, cap - _count_today(kind))


async def _hit_checkpoint(page) -> bool:
    """True if the current page is a LinkedIn security checkpoint / CAPTCHA /
    'unusual activity' wall rather than the page we asked for."""
    try:
        url = (page.url or "").lower()
        if any(m in url for m in _CHECKPOINT_MARKERS):
            return True
        body = (await page.inner_text("body"))[:2000].lower()
        return any(m in body for m in _CHECKPOINT_MARKERS)
    except Exception:
        return False


async def _collect_posts(page, max_posts: int) -> list[dict]:
    """Scrolls the feed and returns [{urn, author, text, like_btn_sel}, ...]."""
    posts: list[dict] = []
    seen_urns: set[str] = set()

    for _ in range(6):  # a handful of scroll passes is enough for max_posts
        cards = await page.query_selector_all("div.feed-shared-update-v2[data-urn]")
        for card in cards:
            urn = await card.get_attribute("data-urn")
            if not urn or urn in seen_urns:
                continue
            seen_urns.add(urn)

            author_el = await card.query_selector(
                "span.feed-shared-actor__name, span.update-components-actor__name"
            )
            author = (await author_el.inner_text()).strip() if author_el else "Unknown"

            text_el = await card.query_selector(
                "div.feed-shared-update-v2__description, "
                "div.update-components-text"
            )
            text = (await text_el.inner_text()).strip() if text_el else ""

            posts.append({"urn": urn, "author": author, "text": text, "card": card})
            if len(posts) >= max_posts:
                return posts

        await page.mouse.wheel(0, 1800)
        await page.wait_for_timeout(1200)

    return posts


async def _like_post(card) -> bool:
    try:
        btn = await card.query_selector(
            'button.react-button__trigger[aria-pressed="false"], '
            'button[aria-label^="Like"][aria-pressed="false"]'
        )
        if not btn:
            return False  # already liked or button not found
        await btn.click(timeout=5000)
        return True
    except Exception as e:
        print(f"[LinkedInEngage] like failed: {e}")
        return False


async def _post_comment(page, card, comment: str) -> bool:
    try:
        comment_btn = await card.query_selector('button[aria-label^="Comment"]')
        if comment_btn:
            await comment_btn.click(timeout=5000)
            await page.wait_for_timeout(700)
        box = await card.query_selector(
            'div.ql-editor[contenteditable="true"], '
            'div[role="textbox"][contenteditable="true"]'
        )
        if not box:
            return False
        await box.click()
        await box.type(comment, delay=35)
        await page.wait_for_timeout(400)
        submit_btn = await card.query_selector('button.comments-comment-box__submit-button')
        if submit_btn:
            await submit_btn.click(timeout=5000)
            return True
        return False
    except Exception as e:
        print(f"[LinkedInEngage] comment failed: {e}")
        return False


async def _send_connect_request(page, profile_url: str, note: str = "") -> str:
    """Opens a profile and sends a connection request (with an optional note)."""
    try:
        target = await sess_go_to_profile(page, profile_url)
        if not target:
            return f"Could not open profile: {profile_url}"

        connect_btn = await page.query_selector(
            'button[aria-label^="Invite"], button[aria-label*="Connect" i]'
        )
        if not connect_btn:
            # Sometimes Connect is behind a "More" menu.
            more_btn = await page.query_selector('button[aria-label="More actions"]')
            if more_btn:
                await more_btn.click(timeout=5000)
                await page.wait_for_timeout(500)
                connect_btn = await page.query_selector('div[aria-label*="Connect" i]')
        if not connect_btn:
            return f"Could not find a Connect button on: {profile_url}"

        await connect_btn.click(timeout=5000)
        await page.wait_for_timeout(800)

        if note.strip():
            add_note_btn = await page.query_selector('button[aria-label="Add a note"]')
            if add_note_btn:
                await add_note_btn.click(timeout=5000)
                await page.wait_for_timeout(500)
                note_box = await page.query_selector('textarea[name="message"]')
                if note_box:
                    await note_box.type(note[:280], delay=25)

        send_btn = await page.query_selector(
            'button[aria-label="Send"], button[aria-label="Send now"], button[aria-label="Send invitation"]'
        )
        if send_btn:
            await send_btn.click(timeout=5000)
            return f"Connection request sent to: {profile_url}"
        return f"Opened Connect dialog but could not find Send button for: {profile_url}"
    except Exception as e:
        return f"Connect request failed for {profile_url}: {e}"


async def sess_go_to_profile(page, profile_url: str) -> bool:
    try:
        await page.goto(profile_url, wait_until="domcontentloaded", timeout=30000)
        await page.wait_for_timeout(1500)
        return True
    except Exception as e:
        print(f"[LinkedInEngage] could not open profile {profile_url}: {e}")
        return False


def _generate_comment(post_text: str) -> str:
    if not post_text.strip():
        return "Well said — thanks for sharing this."
    try:
        # Cloud ladder first (Gemini, then any configured provider); the local
        # Ollama model stays as the last resort, so Ollama is no longer required.
        from core import gemini as _g
        txt = _g.text(f"Post:\n{post_text[:800]}", tier=_g.FAST,
                      config={"system_instruction": _COMMENT_SYSTEM_PROMPT},
                      timeout_ms=20_000)
        if txt:
            return txt.strip().strip('"')
        if call_llm_text is None:
            return "Really valuable perspective, thanks for sharing this."
        return call_llm_text(
            prompt=f"Post:\n{post_text[:800]}",
            system=_COMMENT_SYSTEM_PROMPT,
        ).strip().strip('"')
    except Exception as e:
        print(f"[LinkedInEngage] LLM comment generation failed: {e}")
        return "Really valuable perspective, thanks for sharing this."


def linkedin_engage(parameters: dict = None, player=None, session_memory=None) -> str:
    params = parameters or {}
    action = params.get("action", "engage").lower().strip()   # like | comment | engage | report

    if action == "report":
        days = int(params.get("days", 7) or 7)
        text, saved_path = _build_report(days)
        if saved_path:
            text += f"\n\n(Saved to: {saved_path})"
        return text

    if action == "connect":
        profile_url = params.get("profile_url", "").strip()
        note        = params.get("note", "").strip()
        if not profile_url:
            return "Please specify a LinkedIn profile URL to connect with."
        if _confirm is None:
            return "Confirmation system not available — refusing to send a connect request without it."

        cap  = min(int(params.get("connect_cap", _DAILY_CAP_CONNECTS) or _DAILY_CAP_CONNECTS),
                   _HARD_CEILING_CONNECTS)
        left = _quota_left("connect", cap)
        if left <= 0:
            return (f"Daily connection-request limit reached ({cap}/24h). Pass a higher "
                     f"connect_cap (up to {_HARD_CEILING_CONNECTS}) if you want more room, "
                     "or try again after some requests age out of the 24h window.")

        def _run_connect() -> str:
            if _browser_registry is None:
                return "browser_control is not available."
            sess2 = _browser_registry.get("chrome")

            async def _do():
                page = await sess2._get_page()
                if await _hit_checkpoint(page):
                    return ("Stopped: LinkedIn is showing a security checkpoint on this browser "
                            "session. Resolve it manually in the browser first, then try again.")
                result = await _send_connect_request(page, profile_url, note)
                _log_event(profile_url, note or "(no note)", False, False,
                           f"CONNECT_REQUEST: {result}", dry_run=False)
                return result

            return sess2.run(_do(), timeout=60)

        detail = f"Send a LinkedIn connection request to:\n{profile_url}"
        if note:
            detail += f"\nWith note: \"{note[:150]}\""
        detail += f"\n\n({left} of {cap} connection requests left today.)"
        return _confirm.request(
            key=f"linkedin_connect:{profile_url}",
            title="Send LinkedIn connection request?",
            detail=detail,
            run=_run_connect,
        )

    if _browser_registry is None:
        return "browser_control is not available — cannot run LinkedIn automation."

    max_posts = min(int(params.get("max_posts", 5) or 5), _MAX_POSTS_HARD_CAP)
    dry_run   = bool(params.get("dry_run", True))
    like_cap    = min(int(params.get("like_cap", _DAILY_CAP_LIKES) or _DAILY_CAP_LIKES),
                       _HARD_CEILING_LIKES)
    comment_cap = min(int(params.get("comment_cap", _DAILY_CAP_COMMENTS) or _DAILY_CAP_COMMENTS),
                       _HARD_CEILING_COMMENTS)

    sess = _browser_registry.get("chrome")

    async def _run():
        seen = _load_seen()
        result_lines: list[str] = []
        page = await sess._get_page()
        await sess.go_to("https://www.linkedin.com/feed/")
        await page.wait_for_timeout(2500)

        if await _hit_checkpoint(page):
            return ("Stopped: LinkedIn is showing a security checkpoint / verification wall "
                    "on this browser session. Resolve it manually in the browser first — "
                    "running automation through a checkpoint is how accounts get restricted.")

        raw_posts = await _collect_posts(page, max_posts * 3)  # over-fetch, filter below
        if not raw_posts:
            return ("Could not read any posts from the feed at all — this usually means "
                    "LinkedIn's page layout changed and the selectors need updating, not that "
                    "the feed is empty. Check manually before relying on this.")

        new_posts = [p for p in raw_posts if p["urn"] not in seen][:max_posts]
        if not new_posts:
            return "No new connection posts found in the feed right now (all recent ones already seen)."

        likes_left    = _quota_left("liked", like_cap)
        comments_left = _quota_left("commented", comment_cap)

        liked = commented = 0
        for p in new_posts:
            snippet = (p["text"][:120] + "…") if len(p["text"]) > 120 else p["text"]
            comment = ""
            if action in ("comment", "engage"):
                comment = _generate_comment(p["text"])

            if dry_run:
                line = f"[DRY RUN] {p['author']}: \"{snippet}\""
                if comment:
                    line += f"\n   → drafted comment: \"{comment}\""
                result_lines.append(line)
                seen.add(p["urn"])
                _log_event(p["author"], snippet, False, False, comment, dry_run=True)
                continue

            did_like = did_comment = False
            if action in ("like", "engage") and likes_left > 0:
                if await _hit_checkpoint(page):
                    break
                if await _like_post(p["card"]):
                    did_like = True
                    liked += 1
                    likes_left -= 1
                    _human_delay()

            if action in ("comment", "engage") and comment and comments_left > 0:
                if await _hit_checkpoint(page):
                    break
                if await _post_comment(page, p["card"], comment):
                    did_comment = True
                    commented += 1
                    comments_left -= 1
                    _human_delay(8, 16)

            seen.add(p["urn"])
            _log_event(p["author"], snippet, did_like, did_comment, comment, dry_run=False)

        _save_seen(seen)

        if dry_run:
            return (
                f"Dry run — {len(new_posts)} post(s) reviewed, nothing posted:\n\n"
                + "\n\n".join(result_lines)
                + "\n\nRe-run with dry_run=False to actually like/comment."
            )
        note = ""
        if likes_left <= 0 or comments_left <= 0:
            note = "\n(Stopped early — hit today's safety cap on likes and/or comments.)"
        return f"Engaged with {len(new_posts)} post(s): {liked} liked, {commented} commented.{note}"

    try:
        return sess.run(_run(), timeout=180)
    except Exception as e:
        return f"LinkedIn engagement failed: {e}"


# ── Tool declaration (auto-discovered by core/action_loader.py) ─────────────
TOOL = {
    "name": "linkedin_engage",
    "description": (
        "Likes and/or comments on LinkedIn connections' recent feed posts, "
        "using an AI-drafted comment based on each post's own text. Defaults "
        "to a safe dry run that only reports what it would do. Also generates "
        "a history report (action='report'). action='connect' sends a "
        "LinkedIn connection request — this ALWAYS pauses for the user's "
        "explicit on-screen confirmation before sending; it never sends "
        "silently even if asked to."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "like | comment | engage (like+comment) | report | connect. Default: engage",
            },
            "max_posts": {
                "type": "INTEGER",
                "description": "Max number of posts to engage with this run (capped at 15). Default: 5. Ignored for action=report/connect.",
            },
            "dry_run": {
                "type": "BOOLEAN",
                "description": "If true (default), only reports what it WOULD like/comment — nothing is actually posted. Ignored for action=report/connect.",
            },
            "days": {
                "type": "INTEGER",
                "description": "For action=report: how many past days of history to summarise. Default: 7.",
            },
            "profile_url": {
                "type": "STRING",
                "description": "For action=connect: the LinkedIn profile URL to send a connection request to.",
            },
            "note": {
                "type": "STRING",
                "description": "For action=connect: optional short note (max ~280 chars) to include with the request.",
            },
            "like_cap": {
                "type": "INTEGER",
                "description": f"Your own daily (24h) cap on real likes, overriding the default of {_DAILY_CAP_LIKES}. Hard ceiling: {_HARD_CEILING_LIKES}.",
            },
            "comment_cap": {
                "type": "INTEGER",
                "description": f"Your own daily (24h) cap on real comments, overriding the default of {_DAILY_CAP_COMMENTS}. Hard ceiling: {_HARD_CEILING_COMMENTS}.",
            },
            "connect_cap": {
                "type": "INTEGER",
                "description": f"Your own daily (24h) cap on connection requests, overriding the default of {_DAILY_CAP_CONNECTS}. Hard ceiling: {_HARD_CEILING_CONNECTS}.",
            },
        },
        "required": [],
    },
    "handler": linkedin_engage,
}
