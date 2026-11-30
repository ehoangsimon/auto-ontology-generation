"""Outputs: the OWL file consumed by ingestion, and a compact extraction schema.

Conventions follow the existing pipeline (one `#` namespace, SCREAMING_SNAKE local names,
reference IRIs never used as subjects, property links always `subPropertyOf`). Catalogue
annotations match the production `catalog_schema_loader` (tests/test_contract.py):
- only object properties are read, in a fixed annotation namespace;
- `catalogDirection` is "forward" (domain named, range listed) or "reverse"; anything else is
  skipped, and a missing value means forward.
`extraction_schema_loader` reads every object property and ignores `extractable`, which is kept
because the READMEs describe other readers.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass

from . import checks
from .naming import fold
from .schema import Config, Link, OntologyModel, other_language

RDF = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
RDFS = "http://www.w3.org/2000/01/rdf-schema#"
OWL = "http://www.w3.org/2002/07/owl#"
SKOS = "http://www.w3.org/2004/02/skos/core#"
XSD = "http://www.w3.org/2001/XMLSchema#"
XML = "http://www.w3.org/XML/1998/namespace"

PLACEHOLDER = "http://example.org/ontology/shared#"


@dataclass(frozen=True)
class CatalogEntry:
    subject: str
    relation: str
    target: str
    direction: str  # forward | reverse
    cqs: tuple[str, ...]


def catalog(m: OntologyModel) -> tuple[list[CatalogEntry], list[str]]:
    """What retrieval can list, from ENUMERATE questions, and what it cannot.

    Follows production retrieval: an entry is ONE relation, entries are not chained, the first
    entry for the requested class is used, and nodes carry only their most specific label.
    So only one-relation questions become entries, with one entry per subclass of the listed
    class, and anything retrieval would silently miss is reported.
    """
    wanted: dict[str, dict[str, list[str]]] = {}
    notes: list[str] = []
    for q in m.cqs:
        if q.kind != "enumerate" or checks.check_cq(m, q).status != "covered":
            continue
        if not q.steps:
            notes.append(f"{q.id} liste des choses par attribut seulement : le catalogue a besoin d'une relation, il ne la servira pas")
        elif len(q.steps) > 1:
            tool = ("l'outil de graphe à deux sauts devra y répondre" if len(q.steps) == 2
                    else "ni le catalogue ni l'outil à deux sauts ne peuvent y répondre")
            notes.append(f"{q.id} traverse {len(q.steps)} relations et le catalogue n'en suit qu'une : {tool}")
        else:
            s = q.steps[0]
            d = "forward" if s.direction == "out" else "reverse"
            wanted.setdefault(s.relation, {}).setdefault(d, []).append(q.id)
    entries: list[CatalogEntry] = []
    for name in sorted(wanted):
        r, by = m.rel(name), wanted[name]
        fwd, rev = by.get("forward", []), by.get("reverse", [])
        direction = "reverse" if len(rev) > len(fwd) else "forward"
        lost = fwd if direction == "reverse" else rev
        if lost:
            notes.append(f"« {r.label} » est listée dans les deux sens ; le catalogue garde le sens {'direct' if direction == 'forward' else 'inverse'}, "
                         f"il ne servira donc pas {', '.join(lost)}")
        listed = r.range if direction == "forward" else r.domain
        subs = m.descendants(listed)
        for c in subs:
            ends = (r.domain, c) if direction == "forward" else (c, r.range)
            entries.append(CatalogEntry(ends[0], name, ends[1], direction, tuple(by[direction])))
        if len(subs) > 1:
            kinds = ", ".join(m.cls(c).label for c in subs if c != listed)
            notes.append(f"demander « {m.cls(listed).label} » en général ({', '.join(by[direction])}) ne trouve que les nœuds étiquetés {listed} ; "
                         f"{kinds} peuvent être listés à part. La production doit ajouter les étiquettes des classes parentes pour corriger cela")
    for c in m.classes:
        rivals = [e for e in entries if c.name == (e.target if e.direction == "forward" else e.subject)]
        if len({e.relation for e in rivals}) > 1:
            names = ", ".join(sorted({f"{e.relation} ({', '.join(e.cqs)})" for e in rivals}))
            notes.append(f"« {c.label} » peut être listé par plusieurs relations : {names}. La recherche utilise la première trouvée, sans ordre fixe")
    return entries, notes


def notes(m: OntologyModel, cfg: Config) -> list[str]:
    """Everything the expert should know about how the model will be published."""
    out = aliases(m)[1] + catalog(m)[1]
    if cfg.annotation_namespace == PLACEHOLDER:
        out.append("l'espace de noms des annotations est provisoire : la production ignorera toutes les annotations du catalogue")
    return out


def aliases(m: OntologyModel) -> tuple[dict[str, list[tuple[str, str]]], list[str]]:
    """Synonyms safe to emit, with their language ("" = project language, "2" = second language).
    One claimed by two classes would mistype mentions."""
    claims: dict[str, set[str]] = {}
    for c in m.classes:
        for s in [c.label, *c.synonyms, c.translation, *c.translation_synonyms]:
            if fold(s):
                claims.setdefault(fold(s), set()).add(c.name)
    out, notes = {}, []
    for _, e in m.elements():
        kept, seen = [], {fold(e.label), fold(e.translation)}
        for s, lang in [*((s, "") for s in e.synonyms), *((s, "2") for s in e.translation_synonyms)]:
            if not fold(s) or fold(s) in seen:
                continue
            seen.add(fold(s))
            if claims.get(fold(s), {e.name}) - {e.name}:
                notes.append(f"« {s} » retiré de {e.name} : aussi utilisé par {', '.join(sorted(claims[fold(s)] - {e.name}))}")
            else:
                kept.append((s, lang))
        out[e.name] = kept
    return out, notes


def extraction_schema(m: OntologyModel) -> dict:
    alias, _ = aliases(m)
    return {
        "classes": [
            {"name": c.name, "label": c.label, "translation": c.translation, "definition": c.definition,
             "synonyms": [x for x, _ in alias[c.name]], "parent": c.parent}
            for c in m.classes
        ],
        "relations": [
            {"name": r.name, "label": r.label, "translation": r.translation, "definition": r.definition,
             "domain": r.domain, "range": r.range}
            for r in m.relations
        ],
        "attributes": [
            {"name": a.name, "label": a.label, "translation": a.translation, "definition": a.definition, "class": a.domain,
             "datatype": a.datatype, "allowed_values": a.allowed_values}
            for a in m.attributes
        ],
    }


def to_owl(m: OntologyModel, links: list[Link], cfg: Config) -> str:
    """RDF/XML, byte-identical for identical inputs."""
    for p, u in (("rdf", RDF), ("rdfs", RDFS), ("owl", OWL), ("skos", SKOS), ("shared", cfg.annotation_namespace)):
        ET.register_namespace(p, u)
    root = ET.Element(f"{{{RDF}}}RDF")

    second = other_language(cfg)

    def text(parent, ns: str, tag: str, value: str, lang: bool | str = False) -> None:
        """lang=True: project language; lang="2": second language."""
        el = ET.SubElement(parent, f"{{{ns}}}{tag}")
        el.text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", value)
        if lang:
            el.set(f"{{{XML}}}lang", second if lang == "2" else cfg.language)

    def ref(parent, ns: str, tag: str, iri: str) -> None:
        ET.SubElement(parent, f"{{{ns}}}{tag}").set(f"{{{RDF}}}resource", iri)

    def end(parent, tag: str, name: str, listed: list[str]) -> None:
        """A class, or its union with its subclasses: same meaning, but one catalogue entry each."""
        if len(listed) < 2:
            return ref(parent, RDFS, tag, cfg.namespace + name)
        union = ET.SubElement(ET.SubElement(ET.SubElement(parent, f"{{{RDFS}}}{tag}"), f"{{{OWL}}}Class"), f"{{{OWL}}}unionOf")
        union.set(f"{{{RDF}}}parseType", "Collection")
        for c in listed:
            ET.SubElement(union, f"{{{RDF}}}Description").set(f"{{{RDF}}}about", cfg.namespace + c)

    onto = ET.SubElement(root, f"{{{OWL}}}Ontology")
    onto.set(f"{{{RDF}}}about", cfg.namespace.rstrip("#"))
    text(onto, RDFS, "label", cfg.title, lang=True)
    for local in ("extractable", "isCatalogEnumerable", "catalogDirection"):
        ap = ET.SubElement(root, f"{{{OWL}}}AnnotationProperty")
        ap.set(f"{{{RDF}}}about", cfg.annotation_namespace + local)
    if any(a.allowed_values for a in m.attributes):
        ET.SubElement(root, f"{{{OWL}}}AnnotationProperty").set(f"{{{RDF}}}about", cfg.annotation_namespace + "allowedValue")

    alias, _ = aliases(m)
    entries = catalog(m)[0]
    directions = {e.relation: e.direction for e in entries}
    accepted = {x.element: x for x in links if x.decision == "accepted"}
    tags = {"class": "Class", "relation": "ObjectProperty", "attribute": "DatatypeProperty"}
    for kind, e in sorted(m.elements(), key=lambda x: (list(tags).index(x[0]), x[1].name)):
        el = ET.SubElement(root, f"{{{OWL}}}{tags[kind]}")
        el.set(f"{{{RDF}}}about", cfg.namespace + e.name)
        text(el, RDFS, "label", e.label, lang=True)
        if e.translation and fold(e.translation) != fold(e.label):
            text(el, RDFS, "label", e.translation, lang="2")
        if e.definition:
            text(el, RDFS, "comment", e.definition, lang=True)
        for s, lang in sorted(alias[e.name]):
            text(el, SKOS, "altLabel", s, lang=lang or True)
        if kind == "class" and e.parent:
            ref(el, RDFS, "subClassOf", cfg.namespace + e.parent)
        if kind != "class":
            end(el, "domain", e.domain, [x.subject for x in entries if x.relation == e.name and x.direction == "reverse"])
        if kind == "relation":
            end(el, "range", e.range, [x.target for x in entries if x.relation == e.name and x.direction == "forward"])
        if kind == "attribute":
            ref(el, RDFS, "range", XSD + e.datatype)
            for v in e.allowed_values:
                text(el, cfg.annotation_namespace, "allowedValue", v)
        if e.name in accepted:
            link = accepted[e.name]
            if kind != "class":
                ref(el, RDFS, "subPropertyOf", link.iri)
            elif link.relation == "equivalent":
                ref(el, OWL, "equivalentClass", link.iri)
            else:
                ref(el, RDFS, "subClassOf", link.iri)
        text(el, cfg.annotation_namespace, "extractable", "true")
        if e.name in directions:
            text(el, cfg.annotation_namespace, "isCatalogEnumerable", "true")
            text(el, cfg.annotation_namespace, "catalogDirection", directions[e.name])
    ET.indent(root)
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"
