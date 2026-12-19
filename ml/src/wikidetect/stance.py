"""Python view of the website's src/wiki/stance.json — the same vocabulary
its eval harness compiles (src/wiki/stance.ts). Data is shared; the ~15 lines of
compile logic are duplicated per language by design (no cross-language
imports)."""

import functools
import json
import re

from . import config

_QUOTE_RE = re.compile(r"[“\"][^“”\"]*[”\"]")


@functools.cache
def _categories():
    raw = json.loads(config.STANCE.read_text())
    cats = []
    for cat in raw["categories"]:
        if "terms" in cat:
            terms = sorted(cat["terms"], key=len, reverse=True)
            pattern = r"\b(?:" + "|".join(re.escape(t) for t in terms) + r")\b"
            cats.append((cat["key"], re.compile(pattern, re.I)))
        else:
            flags = re.I if "i" in cat.get("flags", "") else 0
            cats.append((cat["key"], re.compile(cat["regex"], flags)))
    return cats


def without_quotes(s: str) -> str:
    """Kept quotations may contain evaluative language; blank them out so
    only the article's own voice is checked."""
    return _QUOTE_RE.sub("“…”", s)


def stance_hits(text: str) -> list[dict]:
    prose = without_quotes(text)
    found = []
    for key, pattern in _categories():
        hits = sorted(set(pattern.findall(prose)))
        if hits:
            found.append({"key": key, "hits": hits})
    return found
