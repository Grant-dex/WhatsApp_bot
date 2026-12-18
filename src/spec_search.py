"""Small-catalog retrieval over the current tenant's parsed product documents."""
from __future__ import annotations

import heapq
import re
import unicodedata

from database import get_connection

# Model codes are hard constraints. A near match on a different machine is unsafe.
_CODE = re.compile(r"(?<![a-z0-9])[a-z]{1,10}[-_]?\d+[a-z0-9]*(?:-[a-z0-9]+)*(?![a-z0-9])")
_WORDS = re.compile(r"[a-z0-9]+|[\u3400-\u9fff]+")
_STOP = set("the and what is do of a an does for i you can could my this that are how "
            "it please on in me tell with have model about rated unit your our".split())
_FIELDS = {
    "frequency": ("frequency", "频率", "hz", "赫兹"),
    "voltage": ("voltage", "电压", "伏特"),
    "power": ("power", "output", "功率", "kw", "千瓦"),
    "fuel": ("fuel", "燃料", "气源"),
    "warranty": ("warranty", "guarantee", "质保", "保修"),
    "noise": ("noise", "噪音", "噪声"),
    "weight": ("weight", "重量"),
}


def _normalize(s: str) -> str:
    return unicodedata.normalize("NFKC", s).casefold().replace("‑", "-").replace("‐", "-")


def _terms(text: str):
    text = _normalize(text)
    text = re.sub(r"(?<=\d)(?=hz\b|kw\b|kg\b|db\b)", " ", text)
    codes = {s.replace("-", "").replace("_", "") for s in _CODE.findall(text)}
    terms = set()
    for word in _WORDS.findall(_CODE.sub(" ", text)):
        if word[0].isascii():
            if len(word) > 1 and word not in _STOP:
                terms.add(word)
        else:
            terms.update(word[i:i+2] for i in range(len(word)-1))
    fields = {k for k, keys in _FIELDS.items() if terms.intersection(keys)}
    return codes, terms, fields


def _chunks(text: str):
    # Prefer line breaks for spreadsheet rows. Overlap long, unbroken PDF lines.
    start = 0
    while start < len(text):
        end = min(len(text), start + 560)
        split = text.rfind("\n", start + 280, end) if end < len(text) else -1
        if split >= 0:
            end = split + 1
        if text[start:end].strip():
            yield start, text[start:end].strip()
        if end == len(text):
            break
        start = end if split >= 0 else end - 80


def search_specs(question: str, keywords: str = "") -> list[dict]:
    """Return up to three excerpts. Optional model keywords can only break ties."""
    codes, wanted, fields = _terms(question)
    if len(codes) > 1 or not (codes or fields or wanted):
        return []
    _, expansion, _ = _terms(keywords)

    def candidates():
        rows = get_connection().execute(
            "SELECT id,title,content,updated_at FROM product_docs ORDER BY updated_at DESC,id DESC"
        )
        for row in rows:
            title = row["title"][:160]
            title_codes, title_terms, _ = _terms(title)
            if codes and title_codes and not codes <= title_codes:
                continue
            for start, excerpt in _chunks(row["content"]):
                body_codes, terms, present = _terms(excerpt)
                if codes and not codes <= (body_codes | title_codes):
                    continue
                if codes and body_codes - codes:
                    continue
                if fields and not fields <= present:
                    continue
                hits = len(terms & wanted) + 2 * len(title_terms & wanted)
                if not hits and not fields and not codes:
                    continue
                score = 4 * hits + min(3, len(terms & expansion))
                yield score, {
                    "id": f"D{row['id']}@{start}", "title": title, "text": excerpt,
                    "updated_at": row["updated_at"],
                }

    top = [item for _, item in heapq.nlargest(3, candidates(), key=lambda pair: pair[0])]
    # With no explicit model, avoid silently choosing between different machines.
    if not codes and len(set().union(*(_terms(item["title"])[0] for item in top))) > 1:
        return []
    return top
