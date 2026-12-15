"""
AI Providers -- backup AI companies, configured from inside the app.

Open  Settings & Controls (drawer)  ->  PLUGIN SETTINGS  ->  "Backup AI providers".
Paste an API key for any company you use, press TEST, then SAVE. A model id is
optional: leave it blank and Mira picks a suitable model from that company's own list
(and moves to the next one if a model turns out to be paid or unavailable). Ollama / LM Studio run on this PC and need
only a model id. When Gemini hits its free limit, Mira
carries on with the next company automatically -- see core/providers.py.

Only text goes to these companies. Screenshots and Google-grounded search stay
on Gemini. Whatever a call sends goes to whichever company answers it.
"""
import time

import requests

NS = "ai_providers"


def _f(key, label, ftype="text", placeholder=None, default=None):
    d = {"key": key, "label": label, "type": ftype}
    if placeholder:
        d["placeholder"] = placeholder
    if default is not None:
        d["default"] = default
    return d


# (name, label, what to paste as the key, hint for the model id)
_COMPANIES = [
    ("groq",        "Groq",                "API key",                           "model id from console.groq.com"),
    ("cerebras",    "Cerebras",            "API key",                           "model id from cloud.cerebras.ai"),
    ("sambanova",   "SambaNova",           "API key",                           "model id from cloud.sambanova.ai"),
    ("nvidia",      "NVIDIA NIM",          "API key (build.nvidia.com)",        "model id from build.nvidia.com"),
    ("github",      "GitHub Models",       "GitHub token (needs models:read)",  "model id from github.com/marketplace/models"),
    ("openrouter",  "OpenRouter",          "API key",                           "model id from openrouter.ai/models"),
    ("mistral",     "Mistral",             "API key",                           "model id from console.mistral.ai"),
    ("huggingface", "Hugging Face",        "access token",                      "org/model (add :provider if needed)"),
    ("together",    "Together AI",         "API key",                           "model id from api.together.ai"),
    ("cohere",      "Cohere",              "API key",                           "model id from dashboard.cohere.com"),
]
_LOCAL = [
    ("ollama",   "Ollama (on this PC)",    "the model you pulled, e.g. from `ollama list`"),
    ("lmstudio", "LM Studio (on this PC)", "the model loaded in LM Studio"),
]

def _h(label):
    return {"type": "heading", "label": label}


def _note(label):
    return {"type": "note", "label": label}


def _sub(label):
    return {"type": "subheading", "label": label}


_FIELDS = [
    _f("enabled", "Switch to my other AIs when Gemini is busy", "toggle", default=True),
    {"key": "order", "label": "Which AI goes first", "type": "choice",
     "options": ["Gemini first, the others as backup", "Rotate between all working AIs",
                 "Smart: the fastest and most reliable first"],
     "default": "Gemini first, the others as backup"},
    _note("Gemini first: the others only help when Gemini is busy or down. Rotate: calls are "
          "spread over every working AI, so each company's free limit is used and you can see "
          "them all working. Smart: learns from the last calls which AI is fastest and most reliable "
          "and tries it first."),
    _h("Privacy"),
    _f("hide_secrets", "Hide passwords and keys before text goes to a cloud AI", "toggle", default=True),
    _f("hide_pii", "Also hide emails, phone numbers, card and CNIC numbers", "toggle", default=False),
    _f("private_mode", "Private mode: only use AIs on this PC (Ollama / LM Studio)", "toggle", default=False),
    _note("Hidden text is replaced by a marker like [HIDDEN:api-key]; only the kind and the count are "
          "logged (Health page), never the text. AIs on this PC always get the original."),
    _note("Paste an API key and press TEST KEYS. Leave the model id blank and Mira picks the "
          "best one from that company's own list, for both quick and smart tasks."),
    _h("Cloud companies"),
]
for _n, _t, _k, _hint in _COMPANIES:
    _FIELDS += [
        _sub(_t),
        _f(f"{_n}_key",   _k, "password"),
        _f(f"{_n}_fast",  "Model id (optional)", placeholder="blank = Mira picks one"),
    ]
_FIELDS.append(_h("On this PC (no key needed)"))
for _n, _t, _hint in _LOCAL:
    _FIELDS += [
        _sub(_t),
        _f(f"{_n}_fast",  "Model id", placeholder=_hint),
    ]
_FIELDS.append(_h("My own APIs (any OpenAI-style service)"))
for _slot, _title in (("custom", "My API 1"), ("custom2", "My API 2"),
                      ("custom3", "My API 3"), ("custom4", "My API 4")):
    _FIELDS += [
        _sub(_title),
        _f(f"{_slot}_name",  "Name", placeholder="e.g. omniroute"),
        _f(f"{_slot}_url",   "Base URL", placeholder="https://.../v1"),
        _f(f"{_slot}_key",   "API key", "password"),
        _f(f"{_slot}_fast",  "Model id (optional)"),
    ]


def _test(values: dict):
    """TEST button: for each company with a key, send one tiny request. With no model
    id the company's own list is used to pick one, so a key alone is enough."""
    from core import providers
    provs = providers.from_ui(dict(values, enabled=True))
    if not provs:
        return False, "Paste at least one API key first (a model id is optional)."
    lines, all_ok = [], True
    for name, p in provs.items():
        try:
            ok, msg = providers.test_provider(name, p)
        except Exception as e:
            ok, msg = False, f"{type(e).__name__}: {str(e)[:90]}"
        all_ok = all_ok and ok
        lines.append(f"{name}: {msg}")
    return all_ok, "\n".join(lines)


PLUGIN_SETTINGS = {
    "namespace": NS,
    "title": "Backup AI providers",
    "fields": _FIELDS,
    "action": {"label": "TEST KEYS", "run": _test},
}

PLUGIN = {
    "name": "ai_providers_status",
    "description": (
        "Reports which backup AI providers (Groq, Cerebras, Mistral, OpenRouter, ...) "
        "are set up and which are temporarily rate-limited. Use ONLY when the user asks "
        "about backup AI providers, API limits, or why answers are slow. Not for web search."
    ),
    "parameters": {"type": "OBJECT", "properties": {
        "check": {"type": "BOOLEAN", "description": "true = actually test every AI now (takes a few seconds)"}},
        "required": []},
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        from core import gemini
        if (parameters or {}).get("check"):
            res = gemini.check_all()
            bad = [f"{r['label']} is {r['state']}" for r in res if r["state"] != "alive"]
            good = sum(1 for r in res if r["state"] == "alive")
            return (f"Sir, {good} of {len(res)} AIs are working." +
                    (" Not working: " + "; ".join(bad) + "." if bad else " All of them answered."))
        st = gemini.status()
        head = (f"The last answer came from {st['last_label']} ({st['last_kind']}), "
                f"{st['age']} seconds ago. " if st["last"] else "Nothing has needed the backup AIs yet. ")
        parts = [f"{r['label']} is " + (f"rate-limited for {r['wait']} more seconds" if r["state"] == "cooling"
                                        else "ready") for r in st["rows"]]
        return "Sir, " + head + "; ".join(parts) + "."
    except Exception as e:
        return f"Sir, I could not read the provider status: {e}"
