"""
One place where the assistant's one-shot Gemini calls are made.

WHY THIS EXISTS
    The live conversation runs on the Live API and is not what this file is
    about. Everything else — reading a screenshot, parsing a flight page,
    turning a request into a shell command, working out which WhatsApp button
    answers a call — was a separate `genai.Client(...)` built at the point of
    use, with the model name written inline. Sixteen files did it, twenty-six
    times, and not one of them set a timeout.

    That is not tidiness, it is three real faults:

    NO TIMEOUT.  The SDK waits forever by default. `gemini-flash-latest` spent
    an afternoon returning 504 DEADLINE_EXCEEDED, and every one of those calls
    became an unbounded hang — measured at ten seconds of silence while a phone
    rang, and worse elsewhere, because nothing was there to give up.

    NO FALLBACK.  One hardcoded alias meant that when that alias was unwell,
    the feature was simply gone. A ladder costs nothing when the first rung
    works and saves the feature when it does not.

    NO SINGLE PLACE TO CHANGE.  A new model release meant editing sixteen files
    and hoping none were missed.

THE LIVE MODEL DOES THIS WORK, AND IT LEADS THE LADDER
    Not the user's conversation — a separate, throwaway session per call, so
    nothing a plugin asks is ever heard by the person at the microphone.

    It leads because of quota. This is a voice assistant; the Live API is the
    dependency it already has, and it draws on a different pool from the text
    models. On the free tier it is the TEXT pool that runs out, and when it does
    every side call fails and the feature behind it dies with it. Putting Live
    first means ordinary use stops spending the pool that runs dry.

    The reply arrives through output_transcription, because these models refuse
    response_modalities=["TEXT"] with a 1007 — they only speak. That sounds
    fatal for structured output and is not: the transcription is the model's own
    text of what it said, and it returned "Mum ❤ click here for contact info",
    indented Python inside markdown fences, and src/utils/helpers_v2.py
    character for character.

    It cannot carry grounding metadata, so grounded web search stays on REST.

THE LADDER, MEASURED
    Live, one throwaway session:
        connect                     0.24s
        short structured JSON       1.7 - 2.8s
        2300 characters of code     3.39s, not truncated
        three concurrent sessions   all fine, 4.77s wall clock
    REST text models, same prompt, same afternoon:
        gemini-2.5-flash-lite       0.76s   ...then 429, quota exhausted
        gemini-2.5-flash            0.80s   ...then 429
        gemini-flash-lite-latest    2.58s
        gemini-flash-latest         504, every time
    So REST is two to four times quicker while it lasts, and the whole point of
    the ladder is that it does not last. Pinned REST names sit behind Live;
    rolling `-latest` aliases sit behind those, because they were the ones
    having a bad day.

    Where the answer depends only on stable input, cache it and neither pool is
    touched twice: `plugins/_whatsapp_core.py` is the worked example — one
    request per WhatsApp language for the lifetime of the install.
"""
from __future__ import annotations

import asyncio
import json
import sys
import time
import threading
from pathlib import Path

from core import guard as _guard
from core import providers as _providers
from core import telemetry as _telemetry

if getattr(sys, "frozen", False):
    _BASE = Path(sys.executable).parent
else:
    _BASE = Path(__file__).resolve().parent.parent

_KEY_FILE = _BASE / "config" / "api_keys.json"

# Ladders, tried left to right. Change a model HERE and the whole app follows.
FAST = "fast"      # short classification, extraction, one-line decisions
SMART = "smart"    # reasoning, generation, long documents, images
SEARCH = "search"  # grounded search — REST only, see below
CODE = "code"      # long structured/code replies: REST first, Live only as a rescue

# A rung that means "ask the Live model instead", through a short throwaway
# session rather than the REST text API.
#
# WHY IT LEADS
#     This is a voice assistant: the Live API is the dependency it already has,
#     and it draws on a DIFFERENT quota pool from the text models. On the free
#     tier the text pool is the one that runs out — an afternoon of ordinary use
#     exhausts it, and when it does, every one of these side calls fails and the
#     feature behind it dies. The Live pool is untouched by that.
#
# WHAT IT COSTS, MEASURED
#     connect                      0.24s
#     short structured JSON        1.7 - 2.8s   (REST: 0.76s)
#     2300 characters of code      3.39s, not truncated
#     three concurrent sessions    all fine, 4.77s wall clock
#     So it is two to four times slower than REST when REST is available, and
#     infinitely faster than REST when REST is out of quota.
#
# THE THING WORTH KNOWING
#     These models only speak — response_modalities=["TEXT"] is refused with a
#     1007. The reply comes back through output_transcription, which sounds like
#     it would mangle anything structured. It does not: it is the model's own
#     text of what it said, and it survived "Mum ❤ click here for contact info",
#     indented Python inside markdown fences, and src/utils/helpers_v2.py
#     character for character. That is what makes this usable at all.
#
#     What it cannot carry is grounding metadata, so grounded web search stays
#     on REST — see SEARCH.
LIVE = "live"

_LADDERS = {
    FAST: (LIVE, "gemini-2.5-flash-lite", "gemini-2.5-flash"),
    SMART: (LIVE, "gemini-2.5-flash", "gemini-2.5-flash-lite"),
    # Grounded search needs response.candidates[...].grounding_metadata, which a
    # Live turn does not produce. REST only, and it says so rather than silently
    # returning an answer with no sources behind it.
    SEARCH: ("gemini-2.5-flash", "gemini-flash-latest", "gemini-2.5-flash-lite"),
    # A Live turn speaks its answer and we read the transcript, which is fine for
    # short replies but can cut off a long JSON/code reply. The coder wants whole
    # replies, so REST goes first and Live is the fallback when REST is out of quota.
    CODE: ("gemini-2.5-flash", LIVE, "gemini-2.5-flash-lite"),
}

# ── who is answering? (shown in the app, so you can see which AI is working) ──
_last = {"rung": "", "ts": 0.0}


def _note_ok(rung: str, ms: int = 0) -> None:
    if rung != _last["rung"]:
        print(f"[Gemini] now answering with: {rung_label(rung)[0]} ({rung_label(rung)[1]})")
    _last["rung"], _last["ts"] = rung, time.time()
    st = _stat(rung)
    st["ok"] += 1
    st["ms"] = ms
    _cooldown.pop(rung, None)                 # it just answered, so it is not resting any more


def rung_label(rung: str) -> tuple[str, str]:
    """(readable name, kind) where kind is 'google', 'cloud' or 'local'."""
    if rung == LIVE:
        return "Gemini Live", "google"
    if rung.startswith(_providers.PREFIX):
        name = rung[len(_providers.PREFIX):]
        return name, ("local" if name in _providers.LOCAL else "cloud")
    return rung, "google"


def status() -> dict:
    """What the app shows: the rung that answered last, and every rung's state."""
    now, seen, rows = time.monotonic(), set(), []
    for tier in (SMART, FAST, CODE, SEARCH):
        for rung in _ladder_for(tier):
            if rung in seen:
                continue
            seen.add(rung)
            label, kind = rung_label(rung)
            wait = max(0.0, _cooldown.get(rung, 0.0) - now)
            st = _stats.get(rung, {})
            rows.append({"rung": rung, "label": label, "kind": kind,
                         "state": "cooling" if wait > 0 else "ready", "wait": round(wait),
                         "reason": _cool_reason.get(rung, "") if wait > 0 else "",
                         "ok": st.get("ok", 0), "fail": st.get("fail", 0), "ms": st.get("ms", 0),
                         "last_err": st.get("last_err", ""), "probe": st.get("probe")})
    last = _last["rung"]
    return {"last": last, "last_label": rung_label(last)[0] if last else "",
            "last_kind": rung_label(last)[1] if last else "",
            "age": round(time.time() - _last["ts"]) if last else None, "rows": rows}


def snapshot() -> dict:
    """How many answers each AI has given so far (to measure one task: take one before, then used_since)."""
    return {r: s["ok"] for r, s in _stats.items()}


def used_since(snap: dict) -> str:
    """'groq x2, nvidia x1': which AIs answered since `snap`, for the log of a finished task."""
    diff = [(rung_label(r)[0], s["ok"] - snap.get(r, 0)) for r, s in _stats.items() if s["ok"] > snap.get(r, 0)]
    diff.sort(key=lambda x: -x[1])
    return ", ".join(f"{n} x{c}" for n, c in diff) or "none"


def probe(rung: str, timeout_ms: int = 15_000, key: str = "") -> dict:
    """Send ONE tiny real request to this one AI and say whether it is alive.
    -> {"state": "alive" | "limited" | "dead", "detail": str, "ms": int}.
    An AI that is alive gets its cooldown cleared; a dead one is rested so the ladder skips it."""
    t0 = time.monotonic()
    state, detail = "dead", ""
    try:
        if rung.startswith(_providers.PREFIX):
            name = rung[len(_providers.PREFIX):]
            p = _providers._providers().get(name)
            if not p:
                return {"state": "dead", "detail": "not set up", "ms": 0}
            ok, msg = _providers.test_provider(name, p)
            state = ("limited" if "rate-limited" in msg else "alive") if ok else "dead"
            detail = msg
        else:
            k = key or api_key()
            if not k:
                return {"state": "dead", "detail": "no Gemini API key", "ms": 0}
            if rung == LIVE:
                r = _live_call("Reply with the single word OK", None, timeout_ms, k)
                state, detail = ("alive", "answered") if r is not None else ("dead", "the Live session gave no answer")
            else:
                client(timeout_ms=timeout_ms, key=k).models.generate_content(
                    model=rung, contents="Reply with the single word OK")
                state, detail = "alive", "answered"
    except Exception as e:
        seconds, why = _failure_cooldown(str(e))
        state = "limited" if why == "out of quota" else "dead"
        detail = f"{why}: {str(e)[:90]}"
        _cool(rung, seconds, why)
    ms = int((time.monotonic() - t0) * 1000)
    if state == "alive":
        _cooldown.pop(rung, None)
    elif state == "limited" and rung not in _cooldown:
        _cool(rung, 120, "limit reached")
    elif state == "dead" and rung not in _cooldown:          # e.g. a rejected key: do not keep trying it
        _cool(rung, 600 if "reject" in detail else 60, detail[:60])
    _stat(rung)["probe"] = {"state": state, "detail": detail, "ms": ms, "ts": time.time()}
    _telemetry.record(rung, rung_label(rung)[0], rung_label(rung)[1], "probe", "probe",
                      state == "alive", ms, 0, 0, "" if state == "alive" else detail)
    return {"state": state, "detail": detail, "ms": ms}


def check_all(timeout_ms: int = 15_000) -> list:
    """Probe every AI Mira knows about, in parallel (about as long as the slowest one).
    Costs one tiny request per AI."""
    from concurrent.futures import ThreadPoolExecutor
    rungs = [r["rung"] for r in status()["rows"]]
    if not rungs:
        return []
    with ThreadPoolExecutor(max_workers=min(8, len(rungs))) as ex:
        results = list(ex.map(lambda r: probe(r, timeout_ms), rungs))
    return [dict(rung=r, label=rung_label(r)[0], kind=rung_label(r)[1], **res)
            for r, res in zip(rungs, results)]


_rr: dict[str, int] = {}
_preferred: dict[str, str] = {}


def set_preferred(tier: str, spec: str) -> None:
    """Put one AI first for a tier (used for coding). spec is
        ""                         -> automatic (the normal ladder)
        "nvidia"                   -> that backup provider first
        "nvidia:some-model-id"     -> that provider first, with that exact model
        "gemini:gemini-2.5-pro"    -> that Gemini model first
    The rest of the ladder stays behind it, so if the preferred AI is busy the next one answers."""
    spec = (spec or "").strip()
    _providers.OVERRIDE.clear()
    if spec:
        _preferred[tier] = spec
    else:
        _preferred.pop(tier, None)


def _with_preferred(tier: str, ladder: tuple) -> tuple:
    spec = _preferred.get(tier, "")
    if not spec:
        return ladder
    name, _, model = spec.partition(":")
    name = name.strip().lower()
    if name == "gemini":
        rung = model.strip()
        if not rung:
            return ladder
    else:
        rung = _providers.PREFIX + name
        if rung not in ladder:                      # not set up (no key): ignore quietly
            return ladder
        if model.strip():
            _providers.OVERRIDE.clear()
            _providers.OVERRIDE[name] = model.strip()
    return (rung,) + tuple(r for r in ladder if r != rung)


def _ladder_for(tier: str) -> tuple:
    """Google's rungs first, then any other company's rungs from config.

    Providers are text-only, so SEARCH (grounded) never gets them. Their rungs
    look like "@groq" -- see core/providers.py.
    """
    base = _LADDERS.get(tier)
    if base is None:                       # an explicit model name from the user
        return (tier,) + tuple(m for m in _LADDERS[SMART] if m != tier) \
            + _providers.rungs_for(SMART)
    if tier == SEARCH:
        return base
    return _with_preferred(tier, base + _providers.rungs_for(SMART if tier == CODE else tier))


# The Live model to use for one-shot calls. main.py owns the real one; this is
# only the fallback for when this module is imported without it (tests).
_LIVE_FALLBACK = "models/gemini-3.1-flash-live-preview"

# How many one-shot Live sessions may exist at once.
#
# THE USER'S CONVERSATION OUTRANKS EVERY SIDE CALL.
# Nothing here can reach the microphone or the speaker — main.py has exactly one
# `.receive()` and it is bound to its own session, and audio only reaches the
# speaker through that one loop — so a side call cannot answer the user or talk
# over the reply. Verified alongside a live main session: four side calls fired
# while it was connected, each got its own answer, and the main session replied
# correctly both before and after with no errors.
#
# What a side call CAN do is take up a concurrent-session slot. That is the one
# way it could hurt the conversation, so it is capped, and a call that cannot
# get a slot quickly does not queue behind the others — it falls to the REST
# rung, which is what the ladder is for.
# Three, from the measurement: four side calls plus the conversation ran
# together without complaint, so three leaves the conversation a slot in hand
# while still covering any burst this app actually produces — tool calls run one
# after another, and the screen agent's loop is sequential.
_LIVE_SLOTS = threading.BoundedSemaphore(3)
_LIVE_SLOT_WAIT = 3.0

_ONE_SHOT_SYSTEM = (
    "You are a data-processing function, not an assistant and not in a "
    "conversation. There is no person listening to you. Produce exactly the "
    "output the request asks for and nothing else: no greeting, no "
    "acknowledgement, no 'Understood', no explanation, no closing remark, no "
    "restating of the question. If the request asks for JSON, emit only the "
    "JSON. If it asks for code, emit only the code. If it asks for one word, "
    "emit that one word. Preserve the exact spelling, punctuation, capitals "
    "and whitespace of anything you are asked to copy or return."
)

# Milliseconds. Not a preference: the API rejects anything under ten seconds
# with "Minimum allowed deadline is 10s", so this is the tightest bound it will
# accept. Callers with a long job (a whole document, a big image) pass more.
DEFAULT_TIMEOUT_MS = 10_000
MIN_TIMEOUT_MS = 10_000

_key_lock = threading.Lock()
_cached_key: str | None = None

# A rung that answered 429 is out of quota, and on the free tier it will stay
# that way for a while. Retrying it on every single call is a wasted round trip
# in front of every request the assistant makes — measured on this key, the
# lite rung was 429ing continuously, so every call was paying for it before
# reaching the model that could actually answer. Remembering that for a few
# minutes turns the ladder from a cost into a saving.
_COOLDOWN_SECONDS = 300
_EARLY_RUNG_TIMEOUT_MS = 45_000


def _failure_cooldown(msg: str) -> tuple[float, str]:
    """How long to leave a rung alone after it failed, and a short reason. Before
    this, only quota errors rested a rung: a Gemini that was down, slow or rejecting
    the key was retried FIRST on every call (each waiting out the full timeout) and
    the backup AIs behind it were barely reached."""
    low = msg.lower()
    if "429" in msg or "resource_exhausted" in low or "quota" in low or "rate limit" in low:
        return float(_COOLDOWN_SECONDS), "out of quota"
    if any(x in low for x in ("401", "403", "404", "permission_denied", "unauthenticated",
                              "api key not valid", "invalid api key", "not_found", "not found")):
        return 600.0, "rejected: key or model id problem"
    return 60.0, "unavailable (timeout / overloaded / network)"
_cooldown: dict[str, float] = {}
_cool_lock = threading.Lock()


_cool_reason: dict[str, str] = {}
_stats: dict[str, dict] = {}                  # rung -> how it has been doing since Mira started


def _stat(rung: str) -> dict:
    return _stats.setdefault(rung, {"ok": 0, "fail": 0, "ms": 0, "last_err": "", "probe": None})


def _cool(model: str, seconds: float | None = None, why: str = "") -> None:
    with _cool_lock:
        _cooldown[model] = time.monotonic() + (seconds or _COOLDOWN_SECONDS)
        if why:
            _cool_reason[model] = why


def _cooling(model: str) -> bool:
    with _cool_lock:
        until = _cooldown.get(model, 0.0)
        if until and time.monotonic() < until:
            return True
        _cooldown.pop(model, None)
        return False


def api_key(refresh: bool = False) -> str:
    """The Gemini key from config/api_keys.json. Cached; never raises."""
    global _cached_key
    with _key_lock:
        if _cached_key is not None and not refresh:
            return _cached_key
        try:
            data = json.loads(_KEY_FILE.read_text(encoding="utf-8"))
            _cached_key = str(data.get("gemini_api_key") or "")
        except Exception:
            _cached_key = ""
        return _cached_key


def client(timeout_ms: int = DEFAULT_TIMEOUT_MS, key: str = ""):
    """A configured genai.Client with a deadline on it. Raises if there is no
    key, because a caller that cannot work without one should say so."""
    from google import genai
    from google.genai import types as gtypes

    key = key or api_key()
    if not key:
        raise RuntimeError("no Gemini API key is configured")
    return genai.Client(
        api_key=key,
        http_options=gtypes.HttpOptions(timeout=max(MIN_TIMEOUT_MS, int(timeout_ms))),
    )


class _Reply:
    """What a Live turn hands back, shaped like the REST response's `.text` so
    every existing call site keeps working unchanged."""

    __slots__ = ("text",)

    def __init__(self, text: str):
        self.text = text


def _live_model() -> str:
    """Whatever main.py is running, so upgrading the assistant upgrades this."""
    return getattr(sys.modules.get("main"), "LIVE_MODEL", None) or _LIVE_FALLBACK


def _to_live_parts(contents) -> list:
    """REST `contents` -> Live `parts`. Accepts a bare string, a list of
    strings, and the SDK's Part objects (which is how every image is passed
    here), because those are the three shapes the call sites actually use."""
    import base64

    items = contents if isinstance(contents, (list, tuple)) else [contents]
    parts = []
    for item in items:
        if isinstance(item, str):
            parts.append({"text": item})
            continue
        blob = getattr(item, "inline_data", None)
        if blob is not None:
            data = getattr(blob, "data", None)
            mime = getattr(blob, "mime_type", None) or "application/octet-stream"
            if isinstance(data, bytes):
                data = base64.b64encode(data).decode("ascii")
            parts.append({"inline_data": {"mime_type": mime, "data": data}})
            continue
        txt = getattr(item, "text", None)
        if txt:
            parts.append({"text": txt})
            continue
        if isinstance(item, dict):
            parts.append(item)
    return parts


async def _live_turn(parts: list, system: str, key: str, timeout_s: float) -> str:
    from google import genai
    from google.genai import types as gtypes

    cl = genai.Client(api_key=key, http_options={"api_version": "v1beta"})
    # Silence the persona, or it answers instead of complying.
    #
    # These are conversational models and they behave like it: asked "Reply with
    # one word: ok" a Live turn came back with "Understood." — it treated the
    # instruction as something to acknowledge rather than something to do. The
    # REST models do not, because nobody ever taught them to be in a
    # conversation. Every call through this module wants a value, not a reply,
    # so the session is told what it is before it is told what to do.
    kwargs = {
        "response_modalities": ["AUDIO"],
        "output_audio_transcription": {},
        "system_instruction": _ONE_SHOT_SYSTEM + (f"\n\n{system}" if system else ""),
    }

    cm = cl.aio.live.connect(model=_live_model(),
                             config=gtypes.LiveConnectConfig(**kwargs))
    session = await asyncio.wait_for(cm.__aenter__(), 30)
    try:
        await session.send_client_content(
            turns={"role": "user", "parts": parts}, turn_complete=True)
        chunks: list[str] = []

        async def drain():
            async for resp in session.receive():
                sc = getattr(resp, "server_content", None)
                if sc and sc.output_transcription and sc.output_transcription.text:
                    chunks.append(sc.output_transcription.text)

        await asyncio.wait_for(drain(), timeout=timeout_s)
        # The transcription can trail the audio turn by a beat; a short second
        # drain stops a reply being cut mid-token. chat_takeover learned this
        # the same way and for the same reason.
        try:
            await asyncio.wait_for(drain(), timeout=1.5)
        except asyncio.TimeoutError:
            pass
        return "".join(chunks).strip()
    finally:
        try:
            await cm.__aexit__(None, None, None)
        except Exception:
            pass


def _live_call(contents, config, timeout_ms: int, key: str):
    """One throwaway Live session, run on its own loop in its own thread.

    A dedicated thread rather than asyncio.run() on the caller's: these are
    invoked from plugin executor threads, from UI worker threads and from
    main.py's own event loop, and asyncio.run() inside a thread that already has
    a running loop raises. Its own thread has no loop to collide with, wherever
    it was called from.

    Reconnecting costs 0.24s, so nothing is kept alive between calls — no
    session lifetime cap to manage, no GoAway to handle, no shared state.
    """
    system = ""
    if config is not None:
        system = getattr(config, "system_instruction", None) or \
            (config.get("system_instruction") if isinstance(config, dict) else "") or ""

    parts = _to_live_parts(contents)
    if not parts:
        return None

    if not _LIVE_SLOTS.acquire(timeout=_LIVE_SLOT_WAIT):
        # Every slot is busy. Do not wait it out: falling to REST costs less
        # than holding a session the user's conversation might want.
        raise RuntimeError("no free Live slot — leaving them for the conversation")

    box: dict = {}

    def runner():
        try:
            box["text"] = asyncio.run(
                _live_turn(parts, str(system), key, max(10.0, timeout_ms / 1000.0)))
        except BaseException as e:                     # noqa: BLE001
            box["error"] = e

    try:
        th = threading.Thread(target=runner, daemon=True, name="gemini-live-oneshot")
        th.start()
        th.join(timeout=max(15.0, timeout_ms / 1000.0 + 20.0))
    finally:
        _LIVE_SLOTS.release()
    if "error" in box:
        raise box["error"]
    text = box.get("text")
    return _Reply(text) if text else None


def call(contents, tier: str = FAST, config=None,
         timeout_ms: int = DEFAULT_TIMEOUT_MS, key: str = ""):
    """Run one generation, walking the ladder until one answers.

    Returns the SDK's own response object, so callers that need more than the
    text — grounding metadata, candidates, usage — still get it. Returns None
    when every model on the ladder failed; the reason for each is printed, since
    a silent None during a session nobody can debug is how the original problem
    stayed hidden.
    """
    # `tier` is normally FAST or SMART. Anything else is taken to be an explicit
    # model name — screen_agent lets the user pick one in its settings — and it
    # is tried first, with the reasoning ladder behind it. So a user's choice is
    # honoured, and a user's choice that is having an outage still degrades to
    # something that answers instead of to nothing.
    ladder = _ladder_for(tier)
    ladder_tier = SMART if tier == CODE else (tier if tier in _LADDERS else SMART)

    resolved_key = key or api_key()
    gs = _guard.settings()
    if gs["private_mode"]:
        # Private mode: side tasks are only ever sent to AIs on THIS PC.
        ladder = tuple(m for m in ladder if m.startswith(_providers.PREFIX)
                       and m[len(_providers.PREFIX):] in _providers.LOCAL)
        if not ladder:
            print("[Privacy] Private mode is on, but no AI on this PC (Ollama / LM Studio) is set up. "
                  "Nothing was sent anywhere.")
            return None
    elif not resolved_key:
        # Without a Gemini key the Google rungs cannot work, but the backup AIs still can.
        # (Before, this returned None and a user with only e.g. a Groq key got nothing at all.)
        ladder = tuple(m for m in ladder if m.startswith(_providers.PREFIX))
        if not ladder:
            print("[Gemini] no Gemini API key and no backup AI is set up (gear -> AI & coding)")
            return None

    tried = [m for m in ladder if not _cooling(m)] or list(ladder)
    mode = _providers.order_mode()
    if tier not in (SEARCH, CODE) and mode == "rotate":
        # "Rotate" mode: spread the calls over every working AI instead of always starting with
        # Gemini. Each company has its own free limit, so this uses all of them and you can
        # see them all working.
        front = [m for m in tried if m != LIVE]
        if len(front) > 1:
            k = _rr.get(tier, 0) % len(front)
            _rr[tier] = k + 1
            tried = front[k:] + front[:k] + [m for m in tried if m == LIVE]
    elif tier not in (SEARCH, CODE) and mode == "smart":
        # "Smart" mode: the AI that has been fastest AND most reliable lately goes first.
        # Every 8th call the least-tried AI goes first instead, so a newly added or recovered
        # AI still gets a chance to prove itself.
        front = [m for m in tried if m != LIVE]
        if len(front) > 1:
            scored = {m: _telemetry.score(m) for m in front}
            front.sort(key=lambda m: -scored[m][1])
            n_calls = _rr.get("smart", 0) + 1
            _rr["smart"] = n_calls
            if n_calls % 8 == 0:
                rare = min(front, key=lambda m: scored[m][0])
                front.remove(rare)
                front.insert(0, rare)
            tried = front + [m for m in tried if m == LIVE]

    purpose = "code" if tier == CODE else str(tier)
    safe_cache: dict = {}

    def contents_for(rung: str):
        """The original text for AIs on this PC; secrets hidden for everything that leaves it."""
        local = rung.startswith(_providers.PREFIX) and rung[len(_providers.PREFIX):] in _providers.LOCAL
        if local or not gs["hide_secrets"]:
            return contents
        if "v" not in safe_cache:
            new, counts = _guard.redact_contents(contents, "code" if tier == CODE else "strict", gs["hide_pii"])
            safe_cache["v"] = new
            if counts:
                _telemetry.record_redactions(counts)
                print(f"[Privacy] hid {sum(counts.values())} secret(s) ({', '.join(sorted(counts))}) "
                      "before sending to a cloud AI")
        return safe_cache["v"]

    chars_in = _telemetry_len(contents)

    def rec(rung, label, ok, ms, err="", out=0):
        _telemetry.record(rung, label, rung_label(rung)[1], str(tier), purpose, ok, ms, chars_in, out, err)

    failures: list[str] = []
    for i, model in enumerate(tried):
        label = rung_label(model)[0]
        # A rung that hangs must not hold up the ones behind it: while there is somewhere
        # else to go, give it a shorter leash. The last rung gets the full time.
        t_ms = timeout_ms if i == len(tried) - 1 else min(timeout_ms, _EARLY_RUNG_TIMEOUT_MS)
        t_start = time.monotonic()
        try:
            if model.startswith(_providers.PREFIX):
                text_out = _providers.generate(model, ladder_tier, contents_for(model), config,
                                               _ONE_SHOT_SYSTEM, t_ms,
                                               purpose="code" if tier == CODE else "")
                if text_out:
                    ms = int((time.monotonic() - t_start) * 1000)
                    _note_ok(model, ms)
                    rec(model, label, True, ms, out=len(text_out))
                    return _Reply(text_out)
                raise RuntimeError("the provider's reply was empty")
            if model == LIVE:
                reply = _live_call(contents_for(model), config, t_ms, resolved_key)
                if reply is not None:
                    ms = int((time.monotonic() - t_start) * 1000)
                    _note_ok(model, ms)
                    rec(model, label, True, ms, out=len(getattr(reply, "text", "") or ""))
                    return reply
                raise RuntimeError("the Live turn came back empty")
            cl = client(timeout_ms=t_ms, key=resolved_key)
            kwargs = {"model": model, "contents": contents_for(model)}
            if config is not None:
                kwargs["config"] = config
            result = cl.models.generate_content(**kwargs)
            ms = int((time.monotonic() - t_start) * 1000)
            _note_ok(model, ms)
            try:
                out_len = len(getattr(result, "text", "") or "")
            except Exception:
                out_len = 0
            rec(model, label, True, ms, out=out_len)
            return result
        except _providers.Unsupported:
            continue                     # needs images/search: Gemini-only
        except _providers.ProviderLimit as e:
            _cool(model, e.retry_after, "limit reached")
            _stat(model)["fail"] += 1
            _stat(model)["last_err"] = "limit reached / overloaded"
            rec(model, label, False, int((time.monotonic() - t_start) * 1000), "limit reached / overloaded")
            failures.append(f"{label}: limit/overloaded")
            print(f"[Gemini] {label}: {e} -- skipping it for {e.retry_after:.0f}s, trying the next AI")
        except Exception as e:
            seconds, why = _failure_cooldown(str(e))
            _cool(model, seconds, why)    # EVERY kind of failure now rests the rung, not only 429
            _stat(model)["fail"] += 1
            _stat(model)["last_err"] = f"{why}: {str(e)[:100]}"
            rec(model, label, False, int((time.monotonic() - t_start) * 1000), f"{why}: {str(e)[:80]}")
            failures.append(f"{label}: {why}")
            print(f"[Gemini] {label} failed ({why}): {type(e).__name__}: {str(e)[:120]} "
                  f"-- skipping it for {seconds:.0f}s, trying the next AI")
    if failures:
        print("[Gemini] every AI failed: " + " | ".join(failures))
        if not _providers.rungs_for(ladder_tier):
            print("[Gemini] no backup AI is set up. Open the app: gear -> AI PROVIDERS, add a key, press Test.")
    return None


def _telemetry_len(contents) -> int:
    try:
        if isinstance(contents, str):
            return len(contents)
        return sum(len(x) if isinstance(x, str) else 0 for x in (contents if isinstance(contents, (list, tuple)) else [contents]))
    except Exception:
        return 0


def text(contents, tier: str = FAST, config=None,
         timeout_ms: int = DEFAULT_TIMEOUT_MS, key: str = "", default: str = "") -> str:
    """`call`, reduced to the reply text. `default` when nothing answered."""
    resp = call(contents, tier=tier, config=config,
                timeout_ms=timeout_ms, key=key)
    if resp is None:
        return default
    return (getattr(resp, "text", None) or "").strip() or default


def as_json(contents, tier: str = FAST, config=None,
            timeout_ms: int = DEFAULT_TIMEOUT_MS, key: str = "", default=None):
    """`text`, parsed as JSON, tolerating the fences and prose a model wraps it
    in. `default` when nothing answered or the answer would not parse."""
    raw = text(contents, tier=tier, config=config, timeout_ms=timeout_ms, key=key)
    if not raw:
        return default
    if "{" in raw and "}" in raw:
        raw = raw[raw.find("{"): raw.rfind("}") + 1]
    elif "[" in raw and "]" in raw:
        raw = raw[raw.find("["): raw.rfind("]") + 1]
    try:
        return json.loads(raw)
    except Exception as e:
        print(f"[Gemini] reply was not JSON: {e}")
        return default
