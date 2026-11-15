"""Assemble complete evidence sections, independently of archive filenames.

Retrieval selects small passages; conditions, tables and exceptions often live in
their siblings. Keep the retrieved passages first, then add scoped reference
sections and neighbouring sections from the best matching product documents.
"""
from __future__ import annotations

import re


RULES = re.compile(r"\brules\b|правила\s+(?:ответов|консультации|общения)", re.I)
REFERENCE = re.compile(r"числовые|показатели и оговорки|область применения|ограничения|расчёт по объекту", re.I)
BOUNDARY = re.compile(r"чего.*нельзя|важное ограничение|границы|ограничения", re.I)
NUMERIC = re.compile(r"сколько|стоим|цен[аыуе]\b|окуп|экономи|процент|точност|гаранти|срок|порог", re.I)
ASSESS = re.compile(r"оценк|расч[её]т|(?:какие|что).{0,40}(?:нужн|понадоб|сведени|данн)|с чего|невыгод", re.I)
TOPICS = {
    "wholesale": re.compile(r"оптов|\bорэм\b", re.I),
    "metering": re.compile(r"платформ\w*.*уч[её]т|облачн\w*.*уч[её]т|\bаскуэ\b", re.I),
    "solar": re.compile(r"солнеч|\bсэс\b", re.I),
    "losses": re.compile(r"коммерческ\w*\s+потер|поиск\w*\s+потер", re.I),
    "photo": re.compile(r"распознаван|по фотографии", re.I),
}


def topics(text: str) -> set[str]:
    return {name for name, pattern in TOPICS.items() if pattern.search(text)}


def is_rules(doc: dict) -> bool:
    return bool(RULES.search(doc["source"]) or RULES.search(doc["title"]))


def is_policy(doc: dict) -> bool:
    return bool(is_rules(doc) or BOUNDARY.search(doc["heading"]))


def knowledge_rules(chunks: list[dict]) -> str:
    # Never truncate a rule in the middle of a condition or prohibition.
    selected = [doc for doc in chunks if is_rules(doc) or (
        REFERENCE.search(doc["title"]) and doc["heading"].endswith("Общие границы")
    )]
    return "\n\n".join(f"{doc['heading']}\n{doc['text']}" for doc in selected)


class EvidenceAssembler:
    def __init__(self, chunks: list[dict], budget: int = 15_000):
        self.chunks = chunks
        self.budget = budget
        self.rules = knowledge_rules(chunks)
        self.by_source: dict[str, list[dict]] = {}
        for doc in chunks:
            self.by_source.setdefault(doc["source"], []).append(doc)

    def assemble(self, ranked: list[dict], query: str = "", active_topics: set[str] | None = None) -> list[dict]:
        if not ranked:
            return []
        required = [doc for doc in ranked if doc.get("required_evidence")]
        facets = [doc for doc in ranked if doc.get("facet_evidence")]
        if required:
            # Explicit section matches are the answer's anchor. Broad BM25 results
            # often share a product name but answer an entirely different question.
            extra = [doc for doc in ranked if not doc.get("required_evidence")]
            compound = query.count("?") > 1 or re.search(
                r"\b(?:и|а)\s+(?:можно|нужно|сколько|какие|есть|поддерж\w*|что|как)\b", query, re.I,
            )
            ranked = [*facets, *required, *(extra[:3] if compound else [])]
        active = set(active_topics or topics(query))
        for doc in ranked[:3] if not active else []:
            # Reference headings name the product, whereas their titles are generic.
            active.update(topics(doc["heading"] if REFERENCE.search(doc["title"]) else doc["title"]))
        # Units alone must not bring another product's requirements into the answer.
        if active:
            ranked = [doc for doc in ranked if doc.get("facet_evidence") or doc.get("required_evidence") or not topics(
                doc["heading"] if REFERENCE.search(doc["title"]) else doc["title"]
            ) or active.intersection(topics(doc["heading"] if REFERENCE.search(doc["title"]) else doc["title"]))]
        if active == {"solar"} and not re.search(r"уч[её]т|сч[её]тчик|присоедин|категор", query, re.I):
            ranked = [doc for doc in ranked if doc.get("facet_evidence") or doc.get("required_evidence") or not re.search(
                r"уч[её]т|категор|порог|рынок", doc["title"], re.I,
            )]
        if not NUMERIC.search(query):
            ranked = [doc for doc in ranked if doc.get("facet_evidence") or doc.get("required_evidence") or not re.search(
                r"(?:^| / )(?:Точность|Числовые показатели|Пороги, связанные с учётом|Пороговые значения)",
                doc["heading"], re.I,
            )]
        scoped = []
        for doc in facets:
            active.update(topics(doc["heading"] if REFERENCE.search(doc["title"]) else doc["title"]))
        for doc in self.chunks:
            if REFERENCE.search(doc["title"]) and active.intersection(topics(doc["heading"])):
                if re.search(r"числовые|показатели и оговорки", doc["title"], re.I) and not NUMERIC.search(query):
                    continue
                if "Расчёт по объекту" in doc["title"] and not ASSESS.search(query):
                    continue
                scoped.append(doc)
            elif active.intersection(topics(doc["title"])) and BOUNDARY.search(doc["heading"]):
                scoped.append(doc)

        # Preserve complete multi-part sections before expanding whole products.
        siblings = []
        for seed in ranked:
            siblings.extend(doc for doc in self.by_source[seed["source"]]
                            if doc["heading"] == seed["heading"])
        selected, seen, remaining = [], set(), self.budget
        # No whole-product expansion: unrelated tables invite unsupported details.
        for doc in [*ranked[:4], *scoped, *ranked[4:], *siblings]:
            if doc["doc_id"] in seen or is_rules(doc):
                continue
            seen.add(doc["doc_id"])
            size = len(doc["heading"]) + len(doc["text"]) + 1
            if size <= remaining:
                selected.append(doc)
                remaining -= size
        return selected
