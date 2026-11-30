"""Optional links to standard ontologies, proposed AFTER the domain model exists.

Drop any .ttl/.rdf/.owl/.xml/.jsonld/.nt (base ontologies and translation overlays) in
`reference/`. A reference file is read-only: it can only be pointed at, never extended.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel
from rdflib import OWL, RDF, RDFS, Graph, URIRef
from rdflib.collection import Collection
from rdflib.namespace import DC, DCTERMS, SKOS, XSD

from . import runlog
from .llm import LLM
from .naming import fold
from .schema import Link, OntologyModel

EXTENSIONS = {".ttl": "turtle", ".rdf": "xml", ".owl": "xml", ".xml": "xml", ".jsonld": "json-ld", ".nt": "nt"}
TERM_STATUS = URIRef("http://www.w3.org/2003/06/sw-vocab-status/ns#term_status")
KINDS = {
    OWL.Class: "class", RDFS.Class: "class", OWL.ObjectProperty: "relation",
    OWL.DatatypeProperty: "attribute", RDF.Property: "property",
}


def _retired(g: Graph, s: URIRef) -> bool:
    if any(str(o).lower() in ("true", "1") for o in g.objects(s, OWL.deprecated)):
        return True
    if any(str(o) == "archaic" for o in g.objects(s, TERM_STATUS)):
        return True
    return any(str(o).strip().upper().startswith("DEPRECATED") for p in (RDFS.label, RDFS.comment) for o in g.objects(s, p))


def _ends(g: Graph, s: URIRef, prop: URIRef) -> list[list[str]]:
    out = set()
    for o in g.objects(s, prop):
        union = g.value(o, OWL.unionOf)
        members = [o] if union is None else list(Collection(g, union))
        named = tuple(sorted(str(x) for x in members if isinstance(x, URIRef)))
        if named and str(OWL.Thing) not in named:
            out.add(named)
    return [list(x) for x in sorted(out)]


@dataclass
class RefTerm:
    iri: str
    kind: str
    labels: list[str] = field(default_factory=list)
    definition: str = ""
    # each entry is one axiom: a class, or the members of a union (any of them satisfies it)
    domains: list[list[str]] = field(default_factory=list)
    ranges: list[list[str]] = field(default_factory=list)
    parents: list[str] = field(default_factory=list)


class Reference:
    def __init__(self, terms: dict[str, RefTerm], problems: list[str]):
        self.terms, self.problems = terms, problems

    @classmethod
    def load(cls, directory: Path, language: str) -> "Reference":
        g, problems = Graph(), []
        files = sorted(p for p in directory.rglob("*") if p.suffix.lower() in EXTENSIONS) if directory.exists() else []
        for f in files:
            try:
                part = Graph().parse(f, format=EXTENSIONS[f.suffix.lower()])
            except Exception as err:  # rdflib parsers raise many unrelated types
                problems.append(f"{f.name}: not readable ({type(err).__name__})")
                continue
            for t in part:
                g.add(t)
        terms: dict[str, RefTerm] = {}
        for rdf_type, kind in KINDS.items():
            for s in g.subjects(RDF.type, rdf_type):
                if not isinstance(s, URIRef) or str(s).startswith((str(OWL), str(RDFS))) or _retired(g, s):
                    continue
                if str(s) in terms and kind == "property":
                    continue
                terms[str(s)] = RefTerm(str(s), kind)
        for iri, t in terms.items():
            u = URIRef(iri)
            labels = [x for p in (SKOS.prefLabel, RDFS.label, SKOS.altLabel) for x in g.objects(u, p)]
            labels.sort(key=lambda x: (getattr(x, "language", None) != language, str(x)))
            t.labels = list(dict.fromkeys(str(x) for x in labels)) or [iri.replace("#", "/").rsplit("/", 1)[-1]]
            notes = [x for p in (RDFS.comment, SKOS.definition, DCTERMS.description, DC.description) for x in g.objects(u, p)]
            notes.sort(key=lambda x: (getattr(x, "language", None) != language, str(x)))
            t.definition = " ".join(str(notes[0]).split())[:400] if notes else ""
            t.domains, t.ranges = _ends(g, u, RDFS.domain), _ends(g, u, RDFS.range)
            if t.kind == "property" and t.ranges:  # rdf:Property: the range tells which kind it is
                literal = [x == str(RDFS.Literal) or x.startswith(str(XSD)) for group in t.ranges for x in group]
                t.kind = "attribute" if all(literal) else "relation" if not any(literal) else "property"
            t.parents = sorted(str(o) for o in g.objects(u, RDFS.subClassOf) if isinstance(o, URIRef))
        return cls(terms, problems)

    def ancestors(self, iri: str) -> set[str]:
        out, todo = set(), [iri]
        while todo:
            x = todo.pop()
            if x not in out:
                out.add(x)
                todo += self.terms[x].parents if x in self.terms else []
        return out


class LinkDraft(BaseModel):
    element: str
    iri: Optional[str]
    relation: Literal["equivalent", "narrower", "none"]
    rationale: str


class LinkDrafts(BaseModel):
    links: list[LinkDraft]


PROMPT = """You link elements of a domain ontology to standard ontology terms.
For each element choose at most one candidate, from its own list:
- equivalent: same meaning and same extension. Rare.
- narrower: every instance (or use) of the domain element is one of the standard term.
- none (iri=null): anything else. Related, vaguely similar or homonymous terms are 'none'.
A generic standard term (agent, thing, group, linkedTo...) that says nothing useful is 'none'.
rationale: one sentence a domain expert understands, in {language}."""


def _score(a: list[str], b: list[str]) -> float:
    best = 0.0
    for x in a:
        for y in b:
            fx, fy = fold(x), fold(y)
            tx, ty = set(fx.split()), set(fy.split())
            overlap = len(tx & ty) / max(1, min(len(tx), len(ty)))
            best = max(best, SequenceMatcher(None, fx, fy).ratio(), 0.85 * overlap)
    return best


def _cos(a: list[float], b: list[float]) -> float:
    na, nb = sum(x * x for x in a) ** 0.5, sum(x * x for x in b) ** 0.5
    return sum(x * y for x, y in zip(a, b)) / (na * nb) if na and nb else 0.0


def candidates(llm: LLM, m: OntologyModel, ref: Reference, top: int = 6) -> dict[str, list[RefTerm]]:
    pool = list(ref.terms.values())
    if not pool:
        return {}
    ref_vec = llm.embed([f"{' / '.join(t.labels[:3])}: {t.definition}" for t in pool])
    els = m.elements()
    el_vec = llm.embed([f"{e.label}: {e.definition}" for _, e in els]) if ref_vec else None
    out: dict[str, list[RefTerm]] = {}
    for i, (kind, e) in enumerate(els):
        lexical, semantic = [], []
        for j, t in enumerate(pool):
            if t.kind != kind and not (t.kind == "property" and kind != "class"):
                continue
            s = _score([e.label, *e.synonyms], t.labels)
            if s >= 0.6:
                lexical.append((s, t.iri))
            if ref_vec and el_vec:
                semantic.append((_cos(el_vec[i], ref_vec[j]), t.iri))
        # reciprocal rank fusion of the two channels
        fused: dict[str, float] = {}
        for ranking in (sorted(lexical, reverse=True)[:20], sorted(semantic, reverse=True)[:20]):
            for rank, (_, iri) in enumerate(ranking):
                fused[iri] = fused.get(iri, 0) + 1 / (60 + rank)
        best = sorted(fused, key=lambda x: (-fused[x], x))[:top]
        if best:
            out[e.name] = [ref.terms[x] for x in best]
    return out


def propose(llm: LLM, m: OntologyModel, ref: Reference, language: str, previous: list[Link], batch: int = 8) -> list[Link]:
    cands = candidates(llm, m, ref)
    names, links = list(cands), []
    runlog.of(llm).info("Comparaison de %d élément(s) avec %d termes standard", len(names), len(ref.terms))
    for start in range(0, len(names), batch):
        part = names[start:start + batch]
        lines = []
        for n in part:
            kind, e = m.get(n)
            ends = f" ({e.domain} -> {e.range})" if kind == "relation" else f" (on {e.domain})" if kind == "attribute" else ""
            lines.append(f"\nELEMENT {n} [{kind}] {e.label}{ends}: {e.definition}")
            lines += [f"  - {t.iri} | {' / '.join(t.labels[:2])} | {t.definition[:120]}" for t in cands[n]]
        out = llm.complete("link", f"{start // batch + 1}", PROMPT.format(language=language), "\n".join(lines), LinkDrafts)
        done = set()
        for d in out.links:
            offered = {t.iri: t for t in cands.get(d.element, [])}
            if d.element not in part or d.element in done or d.relation == "none" or d.iri not in offered:
                continue
            done.add(d.element)
            t = offered[d.iri]
            links.append(Link(element=d.element, iri=t.iri, ref_label=t.labels[0], ref_definition=t.definition,
                              relation=d.relation, rationale=d.rationale))
    decided = {(p.element, p.iri, p.relation): p.decision for p in previous}
    for link in links:
        link.decision = decided.get((link.element, link.iri, link.relation), "pending")
        link.warnings = inference_warnings(m, ref, link, links)
    return links


def inference_warnings(m: OntologyModel, ref: Reference, link: Link, links: list[Link]) -> list[str]:
    """A property link silently asserts the standard's domain/range: say so before accepting."""
    found = m.get(link.element)
    t = ref.terms.get(link.iri)
    if not found or not t or found[0] == "class":
        return []
    _, e = found
    reached: dict[str, set[str]] = {}
    for role, cls_name in (("domain", e.domain), ("range", getattr(e, "range", None))):
        if cls_name:
            reached[role] = {
                a for x in links if x.element in m.ancestors(cls_name) and x.decision != "refused"
                for a in ref.ancestors(x.iri)
            }
    out = []
    for role, declared in (("domain", t.domains), ("range", t.ranges)):
        for group in declared:
            if role in reached and not reached[role] & set(group):
                label = " ou ".join(f"« {ref.terms[c].labels[0] if c in ref.terms else c} »" for c in group)
                out.append(f"accepter implique que tout(e) « {m.cls(getattr(e, role)).label} » utilisé(e) ici est un(e) {label} "
                           f"({'domaine' if role == 'domain' else 'cible'})")
    return out
