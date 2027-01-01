"""Optional desk talk written by Claude, and optional ideas for the idea lab.

Claude writes speech, may choose a terminal lookup, and may PROPOSE a rule for the idea lab in the lab's fixed
grammar. Prices, scores, weights and fills are computed elsewhere and never pass through a model, and code alone
decides whether a proposed rule survives. With no ANTHROPIC_API_KEY, or if a call fails, the rule-based sentence
that was going to be said anyway is used instead, and the lab's own generator proposes the idea.

  line()      one person says one thing (a reaction to being hit, for example)
  reply()     one turn in a conversation: the speaker is shown what was said before and answers it
  research()  a reply where the speaker first looks something up on the terminal (news.py): one or two lookups.
              Claude chooses what to look up. It still never chooses a trade, a price or a weight.
  propose()   one rule for the idea lab to test, as one tool call whose input must fit the lab's grammar. Whoever
              calls it hands in the check (lab.validate) and the idea to use instead when the answer fails it.

Each role's voice is a Markdown file in roles/: floor.md for everyone, then tape.md, book.md, long.md, short.md,
md.md, or quant.md and skeptic.md for the idea lab. quant.md is also the whole of what the model is told when it
proposes a rule. Edit them to change how people talk. They are read on every call.

What is checked before an answer is shown (checks_out), and what is not. The answer is thrown away and the rule-based
sentence is used when it has:
  a number the speaker was never given, however it is written ("1,868.50" and "1868.5" are one number)
  a number with the opposite sign to the one given ("-2.1%" for "+2.1%"), or with another unit ("$", "%", "bp")
  a number word that is not in what they were given (NUMBER_WORDS: "forty", "half", "double" and so on. "one" is
  not in the list, because it is nearly always a pronoun)
  a digit that is not 0 to 9 (a full-width or superscript digit, a fraction sign) or a character that cannot be
  seen, unless the same character was in what they were given
  a call word (LONG, SHORT, WATCH, "No position") the rule-based sentence does not have, or without one it has
  the word "killed" or "survived" when the rule-based sentence does not have it
These are checks on characters and words. They cannot tell that "down" was said for "up", or that a sentence with
no figure in it is false. So talk can still be wrong, and nothing said is ever used to trade.

Cost: the default model is the cheapest one (CLAUDE_MODEL changes it). Every call's tokens are priced and added to
today's spend, and once that reaches CLAUDE_DAILY_CAP dollars (default 1.00, "none" for no cap) no more calls are
made until the next day: the floor carries on with its rule-based lines. A request that was sent and got no answer
(a timeout) may still have been billed, so it is counted at the most it could have cost. After BREAK_AFTER failed
requests in a row no call is made for BREAK_S seconds, so a model that is down is not asked again on every line.

The key and the two settings above are read on the server (environment, or a .env file next to this one) and are
never sent to the browser. NO_CLAUDE=1 turns every API call off, key or no key, and .env is then not even opened.
"""
from __future__ import annotations

import json
import math
import os
import re
import socket
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

SYSTEM = ("You voice one employee on the floor of a small paper-trading hedge fund in a pixel-art game. "
          "Stay in character. Reply with one or two short spoken sentences and nothing else: no disclaimer, "
          "no markdown, no quotation marks. Use only the numbers you are given, exactly as given, and never invent one.")
DEFAULT_MODEL = "claude-haiku-5-5"
# Dollars per million tokens, (input, output), from Anthropic's price list as read on 2026-12-10.
PRICES = {"claude-haiku-5-5": (0.10, 0.50), "claude-haiku-4-5": (1.0, 5.0),
          "claude-sonnet-5-6": (2.0, 10.0), "claude-sonnet-5-5": (2.0, 10.0), "claude-sonnet-5": (2.0, 10.0), "claude-sonnet-4-6": (3.0, 15.0),
          "claude-opus-5-6": (4.0, 20.0), "claude-opus-5-5": (4.0, 20.0), "claude-opus-5": (5.0, 25.0), "claude-opus-4-8": (5.0, 25.0),
          "claude-opus-4-7": (5.0, 25.0), "claude-opus-4-6": (5.0, 25.0),
          "claude-fable-5-2": (8.0, 40.0), "claude-fable-5-1": (10.0, 50.0), "claude-fable-5": (10.0, 50.0)}
# A model that is not listed is charged at the dearest rate on that list, so the cap errs low. It is written out, not
# taken from the table above, so leaving a dear model out of the table can never make an unknown one look cheap.
UNLISTED = (10.0, 50.0)
DEFAULT_CAP = 1.00
BREAK_AFTER, BREAK_S = 3, 600        # failed requests in a row before calls stop, and for how many seconds. Fixed up front, not tuned
ENV_FILE = Path(__file__).with_name(".env")
SPEND_FILE: Path | None = None       # app.py points this into DATA_DIR when it runs as a server; tests leave it unset
spend = {"day": "", "usd": 0.0, "calls": 0, "input_tokens": 0, "output_tokens": 0}
ROLES_DIR = Path(__file__).with_name("roles")
_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
# One figure with what is written around it: a sign that starts a word, a dollar sign, the digits, a unit.
_FIGURE = re.compile(r"(?:(?<![\w.,])([-+\u2212\u2013]))?(\$)?(\d[\d,]*(?:\.\d+)?)(?:\s?(%|percent\b|bps?\b|basis points?\b))?", re.I)
NUMBER_WORDS = ("zero two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen "
                "nineteen twenty thirty forty fifty sixty seventy eighty ninety hundred thousand million billion trillion dozen "
                "half halved double doubled twice triple tripled").split()
_WORDS = re.compile(r"\b(" + "|".join(NUMBER_WORDS) + r")s?\b", re.I)
_CALLS = re.compile(r"\b(LONG|SHORT|WATCH|No position)\b")          # the floor's own call words, exactly as the strategies write them
_VERDICTS = re.compile(r"\b(killed|survived)\b", re.I)               # the idea lab's two verdicts
_cache: dict[tuple, str] = {}
_lock = threading.Lock()
_trouble = {"fails": 0, "until": 0.0}                                 # failed requests in a row, and when calls may start again


def off() -> bool:
    return os.environ.get("NO_CLAUDE", "").strip().lower() in ("1", "true", "yes")


def _env(name: str) -> str:
    """One setting: the environment first, then the .env file next to this one. With NO_CLAUDE=1 the file is never
    opened, so a floor with Claude switched off does not touch the file that holds the key."""
    v = os.environ.get(name, "").strip()
    if not v and not off() and ENV_FILE.is_file():
        for line in ENV_FILE.read_text().splitlines():
            k, _, val = line.partition("=")
            if k.strip() == name and not line.lstrip().startswith("#"):
                v = val.strip().strip("'\"")
    return v


def _setting(name: str) -> str:
    """A setting that is not the key. Read like the key when Claude is on. With NO_CLAUDE=1 only the environment is read."""
    return os.environ.get(name, "").strip() if off() else _env(name)


def enabled() -> bool:
    return not off() and bool(_env("ANTHROPIC_API_KEY"))


def model() -> str:
    return _setting("CLAUDE_MODEL") or DEFAULT_MODEL


def cap() -> float | None:
    """Dollars of Claude calls allowed per day, from the environment or the .env file. None means no cap. Anything
    that is not a number of dollars (and "nan" is not one) is the default."""
    raw = _setting("CLAUDE_DAILY_CAP").lower()
    if raw in ("none", "off", "no"):
        return None
    try:
        limit = float(raw)
    except ValueError:
        return DEFAULT_CAP
    return max(0.0, limit) if math.isfinite(limit) else DEFAULT_CAP


def _today() -> str:
    return time.strftime("%Y-%m-%d")


def _roll() -> None:
    """A new day starts the count again. Call with `_lock` held."""
    if spend["day"] != _today():
        spend.update(day=_today(), usd=0.0, calls=0, input_tokens=0, output_tokens=0)


def capped() -> bool:
    with _lock:
        _roll()
        return cap() is not None and spend["usd"] >= cap()


def paused() -> bool:
    """True for BREAK_S seconds after BREAK_AFTER requests in a row failed: the model is not asked while it is down."""
    with _lock:
        return time.time() < _trouble["until"]


def _failed() -> None:
    with _lock:
        _trouble["fails"] += 1
        if _trouble["fails"] >= BREAK_AFTER:
            _trouble.update(fails=0, until=time.time() + BREAK_S)


def _worked() -> None:
    with _lock:
        _trouble["fails"] = 0


def live() -> bool:
    """Would a call be made right now? A key is set, Claude is not switched off, today's cap is not reached, and
    the last few requests did not all fail."""
    return enabled() and not capped() and not paused()


def _count(x) -> int:
    """A token count as a whole number that is zero or more. Anything else counts as zero."""
    try:
        n = float(x or 0)
    except (TypeError, ValueError):
        return 0
    return int(n) if math.isfinite(n) and n > 0 else 0


def cost(name: str, usage: dict) -> float:
    """What one answer cost in dollars. Cache reads and writes are charged as plain input, which can only overstate it.
    A model that is not in PRICES is charged at UNLISTED, the dearest rate on the list."""
    rate_in, rate_out = PRICES.get(name) or UNLISTED
    tokens_in = sum(_count(usage.get(k)) for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
    return (tokens_in * rate_in + _count(usage.get("output_tokens")) * rate_out) / 1e6


def _charge(name: str, usage: dict) -> None:
    with _lock:
        _roll()
        spend["usd"] += cost(name, usage)
        spend["calls"] += 1
        spend["input_tokens"] += _count(usage.get("input_tokens"))
        spend["output_tokens"] += _count(usage.get("output_tokens"))
        if SPEND_FILE is not None:
            try:                                             # a new file swapped in, so a crash half way leaves the old count whole
                SPEND_FILE.parent.mkdir(parents=True, exist_ok=True)
                tmp = SPEND_FILE.with_name(SPEND_FILE.name + ".tmp")
                tmp.write_text(json.dumps(spend))
                tmp.replace(SPEND_FILE)
            except OSError:
                pass


def load_spend() -> None:
    """Pick up today's spend after a restart, so restarting the server does not reset the cap.

    Only a count that is a real number, zero or more, is taken. If today's dollars cannot be read as one (the file
    was damaged), nobody knows what was spent, so the day is treated as already at the cap: no call until tomorrow."""
    try:
        saved = json.loads(SPEND_FILE.read_text())
        if saved.get("day") != _today():
            return
    except (OSError, ValueError, TypeError, AttributeError):
        return
    usd, limit = saved.get("usd"), cap()
    known = isinstance(usd, (int, float)) and not isinstance(usd, bool) and math.isfinite(usd) and usd >= 0
    with _lock:
        spend.update(day=_today(), usd=float(usd) if known else float(limit or 0.0),
                     **{k: _count(saved.get(k)) for k in ("calls", "input_tokens", "output_tokens")})


def spend_state() -> dict:
    with _lock:
        _roll()
        limit = cap()
        return {"day": spend["day"], "usd": round(spend["usd"], 4), "cap_usd": limit, "calls": spend["calls"],
                "input_tokens": spend["input_tokens"], "output_tokens": spend["output_tokens"],
                "capped": limit is not None and spend["usd"] >= limit, "model": model()}


def _post(body: dict, key: str, timeout: float) -> dict:
    req = urllib.request.Request(
        os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com").rstrip("/") + "/v1/messages",
        data=json.dumps(body).encode(), method="POST",
        headers={"content-type": "application/json", "x-api-key": key, "anthropic-version": "2026-10-21"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def _send(body: dict, key: str, timeout: float) -> dict:
    """One request. A model that does not take an effort setting is asked again without it."""
    try:
        return _post(body, key, timeout)
    except urllib.error.HTTPError as e:
        if e.code != 400 or "output_config" not in body:
            raise
        body.pop("output_config")
        return _post(body, key, timeout)


def _never_sent(e: Exception) -> bool:
    """True when the request cannot have reached the model: nothing was listening, or the name did not resolve."""
    return isinstance(e, urllib.error.URLError) and isinstance(getattr(e, "reason", None), (ConnectionRefusedError, socket.gaierror))


def _worst_case(body: dict) -> dict:
    """The most a request could have cost: one token for every character sent, and every output token it was allowed."""
    return {"input_tokens": len(json.dumps(body)), "output_tokens": _count(body.get("max_tokens"))}


def _call(body: dict, key: str, timeout: float) -> dict:
    """One paid request, counted whatever happens to it.

    An answer is charged by its own token counts. A request that was sent and got no usable answer (a timeout, a
    dropped connection, an answer that is not JSON) may have been billed all the same, so it is charged at
    _worst_case(). An error the API answered with (a 4xx or 5xx) is not billed and is not charged. Every failure
    but a 400 counts toward the pause in paused(): a 400 is the API refusing a setting, and the caller asks again
    without it."""
    try:
        msg = _send(body, key, timeout)
        if not isinstance(msg, dict):
            raise ValueError("the answer is not a message")
    except urllib.error.HTTPError as e:
        if e.code != 400:
            _failed()
        raise
    except Exception as e:
        _failed()
        if not _never_sent(e):
            _charge(body["model"], _worst_case(body))
        raise
    _worked()
    usage = msg.get("usage")
    _charge(body["model"], usage if isinstance(usage, dict) else _worst_case(body) if usage is not None else {})
    return msg


def _text(msg) -> str:
    """The words of an answer, on one line. An answer that is not shaped like one has no words."""
    blocks = msg.get("content") if isinstance(msg, dict) else None
    words = [b["text"] for b in (blocks if isinstance(blocks, list) else [])
             if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str)]
    return " ".join(" ".join(words).split())


def _remember(ck: tuple, value) -> None:
    with _lock:
        _cache[ck] = value
        if len(_cache) > 2000:
            _cache.clear()


def role_prompt(role: str) -> str:
    """The system prompt for a role: roles/floor.md then roles/<role>.md. Without floor.md the built-in rules are used."""
    parts = []
    for name in ("floor", role):
        try:
            parts.append((ROLES_DIR / f"{name}.md").read_text().strip())
        except OSError:
            parts.append(SYSTEM if name == "floor" else "")
    return "\n\n".join(x for x in parts if x)


def numbers(text: str) -> set[str]:
    """Every figure in a piece of text, written one way: '1,868.50', '1868.5' and '01868.50' are the same number."""
    return {f"{float(m.replace(',', '')):.6f}".rstrip("0").rstrip(".") for m in _NUMBER.findall(text)}


def figures(text: str) -> set[tuple[str, str, str]]:
    """Every figure in a piece of text as (the number, its sign, its unit). The sign is "+", "-" or "" when none is
    written. The unit is "$", "%", "bp" or "". A minus sign and a dash written straight before the digits are a minus."""
    out = set()
    for sign, dollar, digits, unit in _FIGURE.findall(text):
        kind = "$" if dollar else "%" if unit.lower() in ("%", "percent") else "bp" if unit else ""
        out.add((f"{float(digits.replace(',', '')):.6f}".rstrip("0").rstrip("."), "+" if sign == "+" else "-" if sign else "", kind))
    return out


def _unreadable(text: str) -> set[str]:
    """Characters that can hide or disguise a number: digits that are not 0 to 9, and characters nobody can see."""
    kinds = {c: unicodedata.category(c) for c in set(text)}
    return {c for c, k in kinds.items() if (k in ("Nd", "No", "Nl") and not c.isascii()) or k == "Cf" or (k == "Cc" and c not in "\n\t\r")}


def decision_words(text: str) -> tuple[set[str], set[str]]:
    """The call words and the verdict words in a piece of text: (LONG/SHORT/WATCH/No position, killed/survived)."""
    return set(_CALLS.findall(text)), {w.lower() for w in _VERDICTS.findall(text)}


def checks_out(said: str, given: str, rule: str) -> bool:
    """May `said` be shown? `given` is everything the speaker was shown, `rule` the rule-based sentence it stands in
    for. The top of this file lists what is checked, and what no check of words can catch."""
    have = figures(given)
    fits = lambda n, sign, unit: any(n == m and (not sign or not s or sign == s) and (not unit or not u or unit == u) for m, s, u in have)
    said_calls, said_verdicts = decision_words(said)
    rule_calls, rule_verdicts = decision_words(rule)
    return (numbers(said) <= numbers(given) and all(fits(*f) for f in figures(said))
            and {w.lower() for w in _WORDS.findall(said)} <= {w.lower() for w in _WORDS.findall(given)}
            and _unreadable(said) <= _unreadable(given)
            and said_calls == rule_calls and said_verdicts <= rule_verdicts)


def _ask(system: str, content: str, fallback: str, cache: bool, timeout: float) -> str:
    """One call. Returns `fallback` if Claude is off, today's cap is reached, the model is being left alone after
    failures, the call fails, the answer cannot be read, or it does not pass checks_out(). Nothing an answer can
    hold makes this raise. An answer that was paid for and thrown away is remembered too, so it is not paid for twice."""
    key = "" if off() else _env("ANTHROPIC_API_KEY")
    if not key:
        return fallback
    ck = (system, content)
    if cache and ck in _cache:
        return _cache[ck]
    if capped() or paused():
        return fallback
    body = {"model": model(), "max_tokens": 1024, "system": system,
            "output_config": {"effort": "low"}, "messages": [{"role": "user", "content": content}]}
    try:
        msg = _call(body, key, timeout)
        text = _text(msg)
        if msg.get("stop_reason") not in ("end_turn", "stop_sequence") or not text or len(text) > 320 or not checks_out(text, content, fallback):
            text = fallback                           # refused, cut off, empty, rambling, or it failed a check
    except Exception:
        return fallback
    if cache:
        _remember(ck, text)
    return text


def line(persona: str, situation: str, fallback: str, cache: bool = True, timeout: float = 10.0, role: str | None = None) -> str:
    """One or two sentences for `persona` about `situation`. Returns `fallback` whenever Claude is off or fails.
    With a `role` the voice comes from that role's file in roles/, as it does for reply()."""
    return _ask(role_prompt(role) if role else SYSTEM, f"You are {persona}.\n{situation}\nSay it in your own voice.", fallback, cache, timeout)


def _turn(persona: str, notes: list[str], said: list[tuple[str, str, str]], ask: str, fallback: str) -> str:
    heard = "\n".join(f"{name} ({title}): {text}" for name, title, text in said) or "Nobody has spoken yet. You go first."
    return (f"You are {persona}.\n\nYour notes:\n" + ("\n".join(f"- {n}" for n in notes) or "- nothing beyond the point below")
            + f"\n\nSaid so far:\n{heard}\n\n{ask}\nThe point you must get across, every number unchanged: {fallback}\n"
            "Say it in your own voice.")


def reply(role: str, persona: str, notes: list[str], said: list[tuple[str, str, str]], ask: str, fallback: str,
          cache: bool = True, timeout: float = 10.0) -> str:
    """One turn of a conversation, in `persona`'s voice.

    `said` is everything said so far on this topic, oldest first, as (name, title, text). `notes` are the speaker's own
    facts. `fallback` is the rule-based sentence: it is the point that must come across, and it is what gets said
    whenever Claude is off or the answer is unusable.
    """
    return _ask(role_prompt(role), _turn(persona, notes, said, ask, fallback), fallback, cache, timeout)


LOOKUPS = {"news": "Latest headlines that name one of the room's companies.",
           "earnings": "Next earnings date for one of the room's companies and what analysts expect.",
           "chart": "Where one of the room's stocks sits against its own past year of prices.",
           "macro": "Gold, oil and the US 10-year yield right now."}


def terminal_tools(tickers: list[str]) -> list[dict]:
    """The lookups a speaker may ask for. A ticker can only be one of the room's own."""
    one = {"type": "object", "properties": {"ticker": {"type": "string", "enum": list(tickers)}}, "required": ["ticker"], "additionalProperties": False}
    none = {"type": "object", "properties": {}, "additionalProperties": False}
    return [{"name": name, "description": text, "input_schema": none if name == "macro" else one} for name, text in LOOKUPS.items()]


def research(role: str, persona: str, notes: list[str], said: list[tuple[str, str, str]], ask: str, fallback: str,
             tickers: list[str], run, max_lookups: int = 2, cache: bool = True, timeout: float = 15.0) -> tuple[str, list[dict]]:
    """A reply where the speaker first looks something up (the first request must be a lookup; they pick which). Returns (what they say, the lookups they made).

    `run(name, ticker)` answers one lookup with a list of text lines; ticker is None for `macro`. It is only ever
    called with a name from LOOKUPS and a ticker from `tickers`, at most `max_lookups` times, and the whole exchange
    is at most three requests. Whatever goes wrong, the result is `fallback` and the lookups made so far.
    """
    key = "" if off() else _env("ANTHROPIC_API_KEY")
    if not key:
        return fallback, []
    system = role_prompt(role)
    content = _turn(persona, notes, said, ask + f" First look this stock up on the terminal: one lookup, or {max_lookups} if the first "
                    "leaves a question. Then answer, and say in a few words what you found.", fallback)
    ck = (system, content, "research", _today())       # what the terminal shows changes by the day, so yesterday's answer is not today's
    if cache and ck in _cache:
        text, log = _cache[ck]
        return text, [dict(x) for x in log]
    if capped() or paused():
        return fallback, []
    messages, log, given, text = [{"role": "user", "content": content}], [], content, fallback
    try:
        for step in range(3):
            body = {"model": model(), "max_tokens": 1024, "system": system, "output_config": {"effort": "low"},
                    "tools": terminal_tools(tickers), "messages": messages}
            if step == 2 or len(log) >= max_lookups:
                body["tool_choice"] = {"type": "none"}        # out of lookups: they have to speak now
            if capped() or paused():
                break
            # the first move is a lookup; which one is theirs to choose. A model that does not take a forced call is asked plainly
            msg = _forced(body, key, timeout, {"type": "any"}) if step == 0 and "tool_choice" not in body else _call(body, key, timeout)
            if msg.get("stop_reason") != "tool_use":
                said_now = _text(msg)
                if msg.get("stop_reason") in ("end_turn", "stop_sequence") and said_now and len(said_now) <= 320 \
                        and checks_out(said_now, given, fallback):
                    text = said_now
                break
            results = []
            for b in msg.get("content", []):
                if not isinstance(b, dict) or b.get("type") != "tool_use":
                    continue
                name, ticker = b.get("name"), (b.get("input") or {}).get("ticker")
                if name not in LOOKUPS or (name != "macro" and ticker not in tickers):
                    out, bad = "That is not something the terminal can show.", True
                elif len(log) >= max_lookups:
                    out, bad = "No lookups left. Answer with what you have.", True
                else:
                    lines = [str(x) for x in run(name, None if name == "macro" else ticker)]
                    log.append({"command": name if name == "macro" else f"{name} {ticker}", "lines": lines})
                    out, bad = "\n".join(lines) or "Nothing found.", False
                    given += "\n" + out
                results.append({"type": "tool_result", "tool_use_id": b.get("id"), "content": out, **({"is_error": True} if bad else {})})
            messages += [{"role": "assistant", "content": msg.get("content", [])}, {"role": "user", "content": results}]
    except Exception:
        return fallback, log
    if cache:
        _remember(ck, (text, [dict(x) for x in log]))
    return text, log


# ---- the idea lab: Claude may propose a rule. It never tests one and never decides whether one survives ----
QUANT, GENERATOR = "Quant (Claude)", "Generator"           # who proposed an idea, as the lab records it
PROPOSE_TOOL = "propose_rule"
PROPOSER = ("You propose trading rules for a paper-trading idea lab to test on old prices. You answer only by calling the "
            "propose_rule tool, once. You choose a rule and nothing else: code decides what the rule buys, at what size, "
            "and whether the idea survives.")
_auto_only: set[str] = set()                                # models that refused a forced tool call: they are asked plainly instead


def proposer_prompt() -> str:
    """What the model is told when it proposes: roles/quant.md on its own, without the floor rules for speech.
    The built-in sentence is used when the file is missing."""
    try:
        return (ROLES_DIR / "quant.md").read_text().strip() or PROPOSER
    except OSError:
        return PROPOSER


def _forced(body: dict, key: str, timeout: float, choice: dict) -> dict:
    """A request whose answer must be a tool call (`choice`). A model that does not take a forced call (a 400) is
    asked again with the choice left to it, and is remembered so the next request skips the refused one. The bigger
    models refuse a forced call, so without this a lookup or a proposal would fail on them every time."""
    name = body["model"]
    if name not in _auto_only:
        try:
            return _call({**body, "tool_choice": choice}, key, timeout)
        except urllib.error.HTTPError as e:
            if e.code != 400:
                raise
            _auto_only.add(name)
    return _call({**body, "tool_choice": {"type": "auto"}}, key, timeout)


def _proposal(body: dict, key: str, timeout: float) -> dict:
    """The request for one proposal: the tool call is forced where the model takes that (see _forced)."""
    return _forced(body, key, timeout, {"type": "tool", "name": PROPOSE_TOOL})


def propose(brief: str, schema: dict, check, fallback: dict, timeout: float = 30.0) -> tuple[dict, str]:
    """One idea for the lab to test, and who proposed it: (spec, QUANT) or (`fallback`, GENERATOR).

    `brief` is what the proposer may know about past ideas (lab.brief(), which never holds a holdout number).
    `schema` is the lab's grammar (lab.SPEC_SCHEMA) and becomes the tool's input_schema. `check` is lab.validate, or
    anything that returns the idea in its accepted form and raises ValueError otherwise: the model's answer is only
    ever used after it passes. `fallback` is the idea used when Claude is off, today's cap is reached, the call
    fails, or the answer does not pass `check`. Every call is priced and counted like any other.

    Never cached: the same brief should be able to give a different idea the next time.
    """
    key = "" if off() else _env("ANTHROPIC_API_KEY")
    if not key or capped() or paused():
        return fallback, GENERATOR
    body = {"model": model(), "max_tokens": 2048, "system": proposer_prompt(), "output_config": {"effort": "low"},
            "tools": [{"name": PROPOSE_TOOL, "description": "Send one rule to the idea lab for testing. The input is the whole rule.",
                       "input_schema": schema}],
            "messages": [{"role": "user", "content": f"{brief}\n\nPropose one new rule by calling {PROPOSE_TOOL}. It must not be an idea "
                                                     "listed above, and not one of them with every weight scaled."}]}
    try:
        msg = _proposal(body, key, timeout)
        if msg.get("stop_reason") != "tool_use":
            return fallback, GENERATOR                      # refused, cut off, or it wrote text and called nothing
        asked = next(b.get("input") for b in msg.get("content", []) if b.get("type") == "tool_use" and b.get("name") == PROPOSE_TOOL)
        return check(asked), QUANT
    except Exception:                                       # the call failed, there was no such tool call, or the rule is outside the grammar
        return fallback, GENERATOR
