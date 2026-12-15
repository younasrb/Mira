"""
Privacy guard: what leaves this PC.

Text sent to a cloud AI goes to someone else's server, and free tiers often keep it. So
before a request is sent to a cloud AI, this hides the things that must never travel:

  * passwords, API keys, tokens, private keys, database URLs     (on by default)
  * email addresses, phone numbers, card numbers, CNIC numbers   (optional)

They are replaced by a marker such as [HIDDEN:api-key]; only the KIND and the COUNT are
logged (Health page), never the hidden text. AIs on this PC (Ollama, LM Studio) get the
original text, because nothing leaves the machine.

"Private mode" goes further: side tasks are only ever sent to AIs on this PC.

Two levels of hiding: "strict" for chat-style text, and "code" for coding tasks, which only
hides real token formats. A code task legitimately contains lines like `password = "x"` in
files being edited; hiding those would make the model's edits not match the file.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
import sys

if getattr(sys, "frozen", False):
    _BASE = Path(sys.executable).parent
else:
    _BASE = Path(__file__).resolve().parent.parent
_KEY_FILE = _BASE / "config" / "api_keys.json"

# real secret FORMATS: safe to hide in any text, including code
_TOKENS = [
    ("private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S)),
    ("private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("anthropic-key", re.compile(r"sk-ant-[A-Za-z0-9_-]{20,}")),
    ("api-key", re.compile(r"sk-[A-Za-z0-9_-]{20,}")),
    ("google-key", re.compile(r"AIza[0-9A-Za-z_-]{30,}")),
    ("aws-key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("github-token", re.compile(r"\b(?:ghp|gho|ghs|ghr|ghu)_[A-Za-z0-9]{30,}\b|github_pat_[A-Za-z0-9_]{40,}")),
    ("slack-token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    ("groq-key", re.compile(r"\bgsk_[A-Za-z0-9]{20,}")),
    ("huggingface-token", re.compile(r"\bhf_[A-Za-z0-9]{30,}")),
    ("nvidia-key", re.compile(r"\bnvapi-[A-Za-z0-9_-]{20,}")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")),
    ("bearer-token", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]{24,}=*")),
]
# patterns that need more care, only for strict (non-code) text
_STRICT = [
    ("database-url", re.compile(r"\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis|amqp)://[^\s:/]+:[^\s@]+@[^\s]+")),
    ("password", re.compile(r"""(?i)\b(pass(?:word|wd)?|pwd|secret|api[_-]?key|token)\b(\s*[=:]\s*)(['"]?)([^\s'"]{6,})\3""")),
]
_PII = [
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("cnic", re.compile(r"\b\d{5}-\d{7}-\d\b")),
    ("phone", re.compile(r"(?<!\d)(?:\+92|0092|0)3\d{2}[- ]?\d{7}(?!\d)|(?<!\w)\+\d{1,3}[ -]?\d{2,4}[ -]?\d{3,4}[ -]?\d{3,4}(?!\d)")),
]
_CARD = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")


def _luhn(digits: str) -> bool:
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d *= 2
            if d > 9:
                d -= 9
        total += d
        alt = not alt
    return total % 10 == 0


def redact(text: str, level: str = "strict", pii: bool = False) -> tuple[str, dict]:
    """-> (text with the secrets replaced, {kind: how many}). level: 'strict' | 'code'."""
    if not text:
        return text, {}
    counts: dict[str, int] = {}

    def bump(kind):
        counts[kind] = counts.get(kind, 0) + 1

    for kind, rx in _TOKENS:
        def sub(m, kind=kind):
            bump(kind)
            return f"[HIDDEN:{kind}]"
        text = rx.sub(sub, text)
    if level != "code":
        for kind, rx in _STRICT:
            if kind == "password":
                def sub_pw(m):
                    if m.group(4).startswith("[HIDDEN"):
                        return m.group(0)
                    bump("password")
                    return f"{m.group(1)}{m.group(2)}{m.group(3)}[HIDDEN:password]{m.group(3)}"
                text = rx.sub(sub_pw, text)
            else:
                def sub_db(m, kind=kind):
                    bump(kind)
                    return f"[HIDDEN:{kind}]"
                text = rx.sub(sub_db, text)
    if pii:
        for kind, rx in _PII:
            def sub_pii(m, kind=kind):
                bump(kind)
                return f"[HIDDEN:{kind}]"
            text = rx.sub(sub_pii, text)

        def sub_card(m):
            digits = re.sub(r"\D", "", m.group(0))
            if 13 <= len(digits) <= 19 and _luhn(digits):      # a real card number, not just digits
                bump("card")
                return "[HIDDEN:card]"
            return m.group(0)
        text = _CARD.sub(sub_card, text)
    return text, counts


def redact_contents(contents, level: str = "strict", pii: bool = False):
    """Same for what the Gemini API takes: a string, or a list mixing strings and parts.
    Non-text parts (images) are passed through untouched. -> (new contents, counts)."""
    total: dict[str, int] = {}

    def one(x):
        if isinstance(x, str):
            new, c = redact(x, level, pii)
            for k, v in c.items():
                total[k] = total.get(k, 0) + v
            return new
        return x
    if isinstance(contents, (list, tuple)):
        return [one(x) for x in contents], total
    return one(contents), total


# ── the user's settings (the AI providers form) ──────────────────────────────
def settings() -> dict:
    """{'hide_secrets': True, 'hide_pii': False, 'private_mode': False} with safe defaults."""
    out = {"hide_secrets": True, "hide_pii": False, "private_mode": False}
    try:
        cfg = json.loads(_KEY_FILE.read_text(encoding="utf-8"))
        ui = (cfg.get("plugin_config") or {}).get("ai_providers") or {}
        for k in out:
            if k in ui:
                out[k] = bool(ui[k])
    except Exception:
        pass
    return out
