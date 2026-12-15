"""
Other companies' free APIs, as extra rungs on core/gemini.py's ladder.

HOW IT FITS
    core/gemini.call() already walks a ladder (Live -> flash-lite -> flash) and
    skips a rung for a few minutes after a 429. This module lets the same
    ladder continue past Google: Groq, OpenRouter, Cerebras, Mistral, ... any
    service that speaks the OpenAI "chat/completions" protocol. Nothing else in
    the app changes -- every call site still says gemini.call()/text()/as_json().

CONFIG  (config/api_keys.json)   -- normally you do not edit this: use the form in the app
    "providers": {
      "groq": {
        "base_url": "https://api.groq.com/openai/v1",
        "api_key":  "gsk_...",
        "models":   {"fast": "<model id>", "smart": "<model id>"}
      },
      "openrouter": {
        "base_url": "https://openrouter.ai/api/v1",
        "api_key":  "sk-or-...",
        "models":   {"fast": "<model id>", "smart": "<model id>"}
      }
    },
    "provider_order": ["groq", "openrouter"]      <- optional

    Model ids change often: copy them from each provider's own model list.
    A provider with no model for a tier is simply not used for that tier.

WHAT THESE RUNGS CANNOT DO
    Text in, text out. A call that carries an image or the google_search tool
    is Gemini-only: those providers are skipped for it (raise Unsupported),
    and the Gemini rungs handle it exactly as before.

PRIVACY
    Whatever a call sends goes to whichever company answers it. Free tiers
    often allow providers to train on prompts. Do not send private text to a
    provider whose terms you have not read.
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

import requests

if getattr(sys, "frozen", False):
    _BASE = Path(sys.executable).parent
else:
    _BASE = Path(__file__).resolve().parent.parent
_KEY_FILE = _BASE / "config" / "api_keys.json"

PREFIX = "@"          # a ladder rung that starts with this is a provider


class Unsupported(Exception):
    """This request needs something a text-only provider does not have."""


class ProviderLimit(Exception):
    """The provider answered 429. `retry_after` is seconds to leave it alone."""

    def __init__(self, msg: str, retry_after: float = 60.0):
        super().__init__(msg)
        self.retry_after = retry_after


def _config() -> dict:
    try:
        data = json.loads(_KEY_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


# Companies the settings panel knows by name. Only the endpoint is built in --
# model ids change too often to guess, so the user pastes those.
BUILTIN = {
    # name:         endpoint (the order here is the order tried when you set no provider_order)
    "groq":        "https://api.groq.com/openai/v1",
    "cerebras":    "https://api.cerebras.ai/v1",
    "sambanova":   "https://api.sambanova.ai/v1",
    "nvidia":      "https://integrate.api.nvidia.com/v1",
    "github":      "https://models.github.ai/inference",
    "openrouter":  "https://openrouter.ai/api/v1",
    "mistral":     "https://api.mistral.ai/v1",
    "huggingface": "https://router.huggingface.co/v1",
    "together":    "https://api.together.xyz/v1",
    "cohere":      "https://api.cohere.ai/compatibility/v1",
}
# Run on your own PC: no key needed, nothing leaves the machine.
LOCAL = {
    "ollama":   "http://localhost:11434/v1",
    "lmstudio": "http://localhost:1234/v1",
}


def _both_tiers(models: dict) -> dict:
    """One model id is enough: it serves the other tier too."""
    m = {k: v for k, v in (models or {}).items() if v}
    if m.get("fast") and not m.get("smart"):
        m["smart"] = m["fast"]
    if m.get("smart") and not m.get("fast"):
        m["fast"] = m["smart"]
    return m


def from_ui(values: dict) -> dict:
    """Provider table from the in-app form (namespace "ai_providers")."""
    values = values or {}
    if not values.get("enabled", True):
        return {}
    out = {}
    for name, url in BUILTIN.items():
        key = str(values.get(f"{name}_key") or "").strip()
        models = _both_tiers({"fast": str(values.get(f"{name}_fast") or "").strip(),
                              "smart": str(values.get(f"{name}_smart") or "").strip()})
        if key:
            out[name] = {"base_url": url, "api_key": key, "models": models}
    for name, url in LOCAL.items():                 # local: counts as "on" once a model id is given
        models = _both_tiers({"fast": str(values.get(f"{name}_fast") or "").strip(),
                              "smart": str(values.get(f"{name}_smart") or "").strip()})
        if models:
            out[name] = {"base_url": url, "api_key": "local", "models": models}
    for slot in ("custom", "custom2", "custom3", "custom4"):     # your own, any OpenAI-style API
        ckey = str(values.get(f"{slot}_key") or "").strip()
        curl = str(values.get(f"{slot}_url") or "").strip()
        if ckey and curl:
            cname = "".join(ch for ch in str(values.get(f"{slot}_name") or slot).lower()
                            if ch.isalnum() or ch in "-_") or slot
            out[cname] = {"base_url": curl, "api_key": ckey,
                          "models": _both_tiers({"fast": str(values.get(f"{slot}_fast") or "").strip(),
                                                 "smart": str(values.get(f"{slot}_smart") or "").strip()})}
    return out


_AUTO: dict[str, tuple[float, dict]] = {}     # name -> (when, {"fast": [ids], "smart": [ids]})
_BAD: dict[tuple, float] = {}                 # (provider, model id) -> when the provider rejected it
_SKIP_IDS = re.compile(r"(embed|whisper|tts|speech|audio|guard|moderat|rerank|image|dall|sdxl|flux|"
                       r"stable-diffusion|vision-only|ocr|translat)", re.I)
_LIKE_CHAT = re.compile(r"(instruct|chat|versatile|llama|qwen|gpt|mistral|gemma|deepseek|glm|kimi|nemotron|phi)", re.I)
_REJECT = (400, 402, 403, 404, 422)           # "this model is not usable for you": try the next one


def _size_b(model_id: str):
    m = re.search(r"(?<![\d.])(\d+(?:\.\d+)?)\s*b(?![a-z])", model_id, re.I)
    return float(m.group(1)) if m else None


def _rank(ids: list) -> dict:
    """Best-first lists of usable chat models. Free ones first, then chat-style names;
    'smart' prefers the biggest, 'fast' prefers a mid-size (~30B) model."""
    ids = [i for i in ids if not _SKIP_IDS.search(i)]
    size = {i: _size_b(i) for i in ids}

    def common(i):
        return (0 if re.search(r":free|-free\b", i, re.I) else 1, 0 if _LIKE_CHAT.search(i) else 1)
    smart = sorted(ids, key=lambda i: (*common(i), -(min(size[i], 200) if size[i] else 40)))
    fast = sorted(ids, key=lambda i: (*common(i), abs((size[i] or 30) - 30)))
    return {"fast": fast[:5], "smart": smart[:5]}


def _auto_models(name: str, p: dict) -> dict:
    """The provider has a key but no model id: ask it what it has and rank the chat
    models. Cached for 5 minutes (failures too, so we never hammer the provider)."""
    now = time.time()
    hit = _AUTO.get(name)
    if hit and (hit[1] or now - hit[0] < 300):
        return hit[1]
    out: dict = {}
    try:
        r = requests.get(p["base_url"].rstrip("/") + "/models",
                         headers={"Authorization": f"Bearer {p['api_key']}"}, timeout=15)
        r.raise_for_status()
        ranked = _rank([m.get("id", "") for m in r.json().get("data", []) if m.get("id")])
        if ranked["smart"]:
            out = ranked
            print(f"[Providers] {name}: no model id set, picked automatically -> "
                  f"fast '{out['fast'][0]}', smart '{out['smart'][0]}'")
        else:
            print(f"[Providers] {name}: has a key but no chat model could be found.")
    except Exception as e:
        print(f"[Providers] {name}: no model id set and the model list could not be read ({str(e)[:80]}).")
    _AUTO[name] = (now, out)
    return out


def _providers() -> dict:
    """In-app form first, then the optional hand-written "providers" block in
    api_keys.json (which wins on a name clash). A key with no model id gets one
    picked automatically."""
    cfg = _config()
    pc = cfg.get("plugin_config")
    ui = pc.get("ai_providers") if isinstance(pc, dict) else None
    out = from_ui(ui if isinstance(ui, dict) else {})
    adv = cfg.get("providers")
    if isinstance(adv, dict):
        for name, p in adv.items():
            if isinstance(p, dict):
                out[name] = dict(p, models=_both_tiers(p.get("models")))
    for name, p in out.items():
        if not p.get("models") and p.get("api_key") and p.get("base_url"):
            m = _auto_models(name, p)
            if m:
                p["models"] = {"fast": m["fast"][0], "smart": m["smart"][0]}
                p["candidates"], p["auto"] = m, True
    return out


def test_provider(name: str, p: dict) -> tuple[bool, str]:
    """One tiny request, used by the TEST button. With no model id it picks one itself."""
    base = p["base_url"].rstrip("/")
    hdr = {"Authorization": f"Bearer {p['api_key']}"}
    explicit = (p.get("models") or {}).get("fast")
    if explicit:
        cands = [explicit]
    else:
        cands = (_auto_models(name, dict(p)) or {}).get("fast", [])
        if not cands:
            return False, "the key could not list any models (is the key right?)"
    errors = []
    for model in cands[:3]:
        t0 = time.time()
        r = requests.post(base + "/chat/completions", headers=hdr, timeout=30, json={
            "model": model, "max_tokens": 5,
            "messages": [{"role": "user", "content": "Reply with the word OK"}]})
        if r.status_code == 429:
            return True, f"key works but is rate-limited right now ({model})"
        if r.ok:
            return True, f"OK ({time.time() - t0:.1f}s)" + ("" if explicit else f", picked '{model}' automatically")
        if r.status_code == 401:
            return False, "the key was rejected (401)"
        errors.append(f"{model}: {r.status_code}")
    return False, "no model worked: " + ", ".join(errors)


def order_mode() -> str:
    """'gemini' (Gemini first, the others as backup), 'rotate' or 'smart'."""
    pc = _config().get("plugin_config")
    ui = pc.get("ai_providers") if isinstance(pc, dict) else None
    v = str(ui.get("order", "")).lower() if isinstance(ui, dict) else ""
    return "rotate" if v.startswith("rotate") else "smart" if v.startswith("smart") else "gemini"


def rotate_mode() -> bool:
    return order_mode() == "rotate"


def rungs_for(tier: str) -> tuple[str, ...]:
    """Ladder entries ('@groq', ...) for a tier, in the configured order."""
    provs = _providers()
    order = _config().get("provider_order")
    names = [n for n in (order if isinstance(order, list) else []) if n in provs]
    names += [n for n in provs if n not in names]
    out = []
    for n in names:
        p = provs[n]
        if p.get("api_key") and p.get("base_url") and (p.get("models") or {}).get(tier):
            out.append(PREFIX + n)
    return tuple(out)


# ── request shaping ─────────────────────────────────────────────────────────
def _system_of(config) -> str:
    if config is None:
        return ""
    if isinstance(config, dict):
        return str(config.get("system_instruction") or "")
    return str(getattr(config, "system_instruction", None) or "")


def _temperature(config):
    if config is None:
        return None
    v = config.get("temperature") if isinstance(config, dict) else getattr(config, "temperature", None)
    return float(v) if isinstance(v, (int, float)) else None


def _has_tools(config) -> bool:
    if config is None:
        return False
    tools = config.get("tools") if isinstance(config, dict) else getattr(config, "tools", None)
    return bool(tools)


def _to_text(contents) -> str:
    """Contents -> one prompt string. Anything that is not text is Unsupported."""
    items = contents if isinstance(contents, (list, tuple)) else [contents]
    out = []
    for it in items:
        if isinstance(it, str):
            out.append(it)
        elif getattr(it, "inline_data", None) is not None:
            raise Unsupported("image/binary input")
        elif isinstance(it, dict):
            if "text" in it:
                out.append(str(it["text"]))
            else:
                raise Unsupported("non-text part")
        elif getattr(it, "text", None):
            out.append(it.text)
        else:
            raise Unsupported("unknown content part")
    return "\n\n".join(out)


# ── the call ────────────────────────────────────────────────────────────────
OVERRIDE: dict[str, str] = {}     # provider -> model id the user wants for CODING only


def generate(rung: str, tier: str, contents, config, one_shot_system: str,
             timeout_ms: int, purpose: str = "") -> str:
    """One chat/completions request to the provider named by `rung`."""
    name = rung[len(PREFIX):]
    p = _providers().get(name) or {}
    model = (p.get("models") or {}).get(tier)
    if not (p.get("api_key") and p.get("base_url") and model):
        raise Unsupported(f"{name} is not configured for tier '{tier}'")
    if _has_tools(config):
        raise Unsupported("tool use / grounded search")

    prompt = _to_text(contents)
    system = one_shot_system
    extra = _system_of(config)
    if extra:
        system = f"{system}\n\n{extra}"

    # A model Mira picked herself may turn out to be paid/gated for this key: then try the
    # next candidate (and remember the bad one) instead of giving the whole provider up.
    if purpose == "code" and OVERRIDE.get(name):          # "use THIS model when coding"
        cands = [OVERRIDE[name]]
    else:
        cands = list((p.get("candidates") or {}).get(tier) or [model]) if p.get("auto") else [model]
    now = time.time()
    cands = [m for m in cands if now - _BAD.get((name, m), 0) > 600] or cands[:1]
    resp = None
    for i, m in enumerate(cands[:4]):
        resp = requests.post(
            p["base_url"].rstrip("/") + "/chat/completions",
            headers={"Authorization": f"Bearer {p['api_key']}",
                     "Content-Type": "application/json"},
            json={"model": m,
                  "messages": [{"role": "system", "content": system},
                               {"role": "user", "content": prompt}],
                  **({"temperature": _temperature(config)} if _temperature(config) is not None else {})},
            timeout=max(10.0, timeout_ms / 1000.0),
        )
        if p.get("auto") and resp.status_code in _REJECT and i < len(cands[:4]) - 1:
            _BAD[(name, m)] = time.time()
            print(f"[Providers] {name}: '{m}' was refused ({resp.status_code}), trying the next model")
            continue
        break
    if resp.status_code == 429:
        try:
            wait = float(resp.headers.get("retry-after", ""))
        except ValueError:
            wait = 60.0
        raise ProviderLimit(f"{name} 429", retry_after=max(5.0, wait))
    if resp.status_code in (500, 502, 503, 504):
        raise ProviderLimit(f"{name} {resp.status_code}", retry_after=30.0)
    resp.raise_for_status()
    data = resp.json()
    return (data["choices"][0]["message"].get("content") or "").strip()
