"""Deterministic quality checks and competency-question coverage. No model calls."""
from __future__ import annotations

import re
from difflib import SequenceMatcher

from .naming import fold, split_label
from .schema import ROLE_FR, Duplicate, CQ, Coverage, Issue, OntologyModel


def coverage(m: OntologyModel) -> list[Coverage]:
    return [check_cq(m, q) for q in m.cqs]


def check_cq(m: OntologyModel, q: CQ) -> Coverage:
    if q.kind == "text_only":
        return Coverage(cq_id=q.id, status="text_only", reason=q.note or "réponse tirée du texte, pas du graphe")

    def gap(reason: str) -> Coverage:
        return Coverage(cq_id=q.id, status="gap", reason=reason)

    if not q.mapped or not q.anchor:
        return gap(q.note or "pas encore reliée au modèle")
    if not m.cls(q.anchor):
        return gap(f"la classe « {q.anchor} » n'existe plus")
    here, trail, on_path = q.anchor, m.cls(q.anchor).label, [q.anchor]
    for s in q.steps:
        r = m.rel(s.relation)
        if not r:
            return gap(f"la relation « {s.relation} » n'existe pas")
        start, end = (r.domain, r.range) if s.direction == "out" else (r.range, r.domain)
        if not m.related(here, start):
            return gap(f"« {r.label} » ne part pas de « {_label(m, here)} »")
        # keep the more specific of the two classes as the step's start
        trail += f" —{r.label}→ " if s.direction == "out" else f" ←{r.label}— "
        trail += _label(m, end)
        here = end
        on_path.append(end)
    for name in q.attributes:
        a = m.attr(name)
        if not a:
            return gap(f"l'attribut « {name} » n'existe pas")
        if not any(m.related(c, a.domain) for c in on_path):
            return gap(f"l'attribut « {a.label} » appartient à « {_label(m, a.domain)} », qui n'est pas sur le chemin")
    if not q.steps and not q.attributes:
        return gap("la question n'utilise ni relation ni attribut")
    if q.attributes:
        trail += " [" + ", ".join(m.attr(a).label for a in q.attributes) + "]"
    return Coverage(cq_id=q.id, status="covered", path=trail, cypher=cypher(m, q, on_path))


def _label(m: OntologyModel, name: str) -> str:
    c = m.cls(name)
    return c.label if c else name


def cypher(m: OntologyModel, q: CQ, on_path: list[str]) -> str:
    """Parameterless Cypher skeleton. Names come from `local_name`, so are safe to inline."""
    pattern, where = "", []
    for i, c in enumerate(on_path):
        subs = m.descendants(c)
        if len(subs) > 1:
            labels = ", ".join(f"'{s}'" for s in subs)
            where.append(f"any(l IN labels(n{i}) WHERE l IN [{labels}])")
            pattern += f"(n{i})"
        else:
            pattern += f"(n{i}:{c})"
        if i < len(q.steps):
            s = q.steps[i]
            pattern += f"-[:{s.relation}]->" if s.direction == "out" else f"<-[:{s.relation}]-"
    out = []
    for name in q.attributes:
        dom = m.attr(name).domain
        i = next(i for i in range(len(on_path) - 1, -1, -1) if m.related(on_path[i], dom))
        out.append(f"n{i}.{name}")
    last = f"n{len(on_path) - 1}"
    ret = f"count(DISTINCT {last})" if q.kind == "aggregate" else ", ".join([last, *out])
    clause = f"\nWHERE {' AND '.join(where)}" if where else ""
    return f"MATCH {pattern}{clause}\nRETURN {ret}"


def used_by_cqs(m: OntologyModel) -> dict[str, list[str]]:
    """Element name -> ids of the covered questions that need it."""
    used: dict[str, list[str]] = {}
    for q in m.cqs:
        if check_cq(m, q).status != "covered":
            continue
        names = {q.anchor, *q.attributes}
        for s in q.steps:
            r = m.rel(s.relation)
            names |= {r.name, r.domain, r.range}
        for a in q.attributes:
            names.add(m.attr(a).domain)
        for n in sorted(names):
            used.setdefault(n, []).append(q.id)
    return used


STOP = {"de", "du", "des", "d", "la", "le", "les", "l", "a", "au", "aux", "en", "par", "pour", "of", "the", "by", "for", "in", "to", "an"}


def _words(text: str) -> set[str]:
    return {w for w in fold(text).split() if w not in STOP}


def _any_label(m: OntologyModel, name: str) -> str:
    found = m.get(name)
    return found[1].label if found else name


def _close(a, b) -> str:
    """Why two elements may be the same concept, or ""."""
    wa = [x for x in (a.label, a.translation, *a.synonyms, *a.translation_synonyms) if fold(x)]
    wb = [x for x in (b.label, b.translation, *b.synonyms, *b.translation_synonyms) if fold(x)]
    if {fold(x) for x in wa} & {fold(x) for x in wb}:
        return "même formulation"
    for x in wa:
        for y in wb:
            sx, sy = fold(x).replace(" ", ""), fold(y).replace(" ", "")
            if min(len(sx), len(sy)) >= 3 and SequenceMatcher(None, sx, sy).ratio() >= 0.85:
                return "formulation presque identique"
            tx, ty = _words(x), _words(y)
            if tx and ty and len(tx & ty) / len(tx | ty) >= 0.6:
                return "en grande partie les mêmes mots"
    return ""


def duplicates(m: OntologyModel, found: list[Duplicate] | None = None) -> list[Duplicate]:
    """Pairs that may be one concept: by wording (code), or reported by a model (`found`).
    Pairs the expert kept apart, or whose elements are gone, are left out."""
    out: dict[str, Duplicate] = {}

    def keep(d: Duplicate) -> None:
        if d.key not in m.kept_apart and d.key not in out and m.get(d.a) and m.get(d.b) and d.a != d.b:
            out[d.key] = d

    for i, a in enumerate(m.classes):
        for b in m.classes[i + 1:]:
            if why := _close(a, b):
                keep(Duplicate(kind="class", a=a.name, b=b.name, reason=why))
    for i, a in enumerate(m.attributes):
        for b in m.attributes[i + 1:]:
            if m.related(a.domain, b.domain) and (why := _close(a, b)):
                keep(Duplicate(kind="attribute", a=a.name, b=b.name, reason=why))
    for i, a in enumerate(m.relations):
        for b in m.relations[i + 1:]:
            if fold(a.label) != fold(b.label) and m.related(a.domain, b.domain) and m.related(a.range, b.range):
                # ingestion picks one per fact, so questions using the other return nothing
                keep(Duplicate(kind="relation", a=a.name, b=b.name, reason="relie les mêmes classes"))
    for d in found or []:
        keep(d)
    return list(out.values())


def specific_name(m: OntologyModel, label: str) -> str:
    """The instance name, or fund-like code ('ESF V'), that a label contains, or ""."""
    f = f" {fold(label)} "
    for x in m.examples:
        if len(fold(x)) >= 4 and f" {fold(x)} " in f:
            return x
    hit = re.search(r"\b[A-Z]{2,}[A-Za-z]*\s+(?:[IVX]{1,4}|\d{1,2})\b", label)
    return hit.group(0) if hit else ""


def lint(m: OntologyModel) -> list[Issue]:
    issues: list[Issue] = []

    def add(sev: str, code: str, el: str, msg: str) -> None:
        issues.append(Issue(severity=sev, code=code, element=el, message=msg))

    names = [e.name for _, e in m.elements()]
    for n in sorted({n for n in names if names.count(n) > 1}):
        add("error", "NAME_CLASH", n, "deux éléments portent ce nom")
    for c in m.classes:
        if c.parent and not m.cls(c.parent):
            add("error", "DANGLING", c.name, f"le parent « {c.parent} » n'existe pas")
        if c.parent and c.name in m.ancestors(c.parent):
            add("error", "CYCLE", c.name, "la classe est son propre ancêtre")
    for x in [*m.relations, *m.attributes]:
        for role in ("domain", "range"):
            v = getattr(x, role, None)
            if v and not m.cls(v):
                add("error", "DANGLING", x.name, f"{ROLE_FR.get(role, role)} « {v} » n'existe pas")

    for kind, e in m.elements():
        if not e.label.strip():
            add("error", "NO_LABEL", e.name, "le libellé est vide")
        if not e.definition.strip():
            add("warning", "NO_DEFINITION", e.name, "pas de définition : l'ingestion devra deviner")
        # questions are a minimum test, not the scope: being unused by them is no reason to flag an element
        if e.origin == "document" and not any(v.verified for v in e.evidence):
            add("info", "UNSUPPORTED", e.name, "aucune citation des documents ne le confirme : vérifiez la définition")
        elif kind == "relation" and e.origin in ("cq", "llm") and not e.evidence:
            add("warning", "NO_EXAMPLE", e.name, "aucune phrase des documents ne relie deux choses de cette façon : à vérifier")
    for c in m.classes:
        if split_label(c.label)[1]:
            add("warning", "TWO_CONCEPTS", c.name, "le libellé réunit deux notions : gardez-en une, mettez l'autre en synonyme")
    if any(c.origin == "category" for c in m.classes):
        for c in m.classes:
            if not c.parent and c.origin != "category":
                add("warning", "NO_CATEGORY", c.name, "n'est sous aucune catégorie principale")
    connected = {v for r in m.relations for v in (r.domain, r.range)} | {a.domain for a in m.attributes}
    for c in m.classes:
        if not connected & set(m.ancestors(c.name) + m.descendants(c.name)):
            add("warning", "ISOLATED", c.name, "aucune relation ni aucun attribut, propre ou hérité")
        if c.parent and any({r.domain, r.range} == {c.name, c.parent} for r in m.relations):
            add("warning", "KIND_OR_LINK", c.name, f"à la fois une sorte de « {_label(m, c.parent)} » et reliée à elle : tout(e) {c.label} est-il vraiment un(e) {_label(m, c.parent)} ?")
        kids = [k for k in m.classes if k.parent == c.name]
        if len(kids) == 1:
            add("info", "SINGLE_CHILD", c.name, f"une seule sous-classe ({kids[0].label}) : ce niveau est-il utile ?")

    for d in duplicates(m):
        add("warning", "POSSIBLE_DUPLICATE" if d.kind != "relation" else "SAME_ENDS", d.a, f"{d.reason} : « {_any_label(m, d.b)} »")
    for kind, e in m.elements():
        hit = specific_name(m, e.label)
        if hit:
            add("warning", "SPECIFIC_NAME", e.name, f"le libellé nomme une chose particulière ({hit}) : c'est une donnée, pas le modèle")
    for c in m.classes:
        if c.origin == "category" and m.descendants(c.name) == [c.name] and c.name not in connected:
            add("warning", "EMPTY_CATEGORY", c.name, "aucune classe, relation ou attribut n'utilise cette catégorie : la supprimer ?")
    for i, a in enumerate(m.relations):
        for b in m.relations[i + 1:]:
            if (a.domain, a.range) == (b.range, b.domain) and a.domain != a.range:
                add("info", "POSSIBLE_INVERSE", a.name, f"« {b.label} » va dans l'autre sens : une seule suffit dans un graphe")
            elif (
                fold(a.label) == fold(b.label)
                and a.domain != b.domain
                and m.related(a.domain, b.domain)
                and m.related(a.range, b.range)
            ):
                add("warning", "REDUNDANT_RELATION", a.name, f"déjà héritée ou répétée sous le nom {b.name}")
    order = {"error": 0, "warning": 1, "info": 2}
    return sorted(issues, key=lambda i: (order[i.severity], i.code, i.element))


def errors(m: OntologyModel) -> list[Issue]:
    return [i for i in lint(m) if i.severity == "error"]
