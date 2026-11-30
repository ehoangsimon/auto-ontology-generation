"""The published OWL, read by the real production loader when it is available locally."""
import importlib.util
import sys
import types
from pathlib import Path

import pytest
from rdflib import Graph

from ontogen import export
from ontogen.edits import apply_edits
from ontogen.schema import CQ, Config, OntologyModel, Step, edit

RUNTIME = Path(__file__).resolve().parent.parent / "runtime"


def model(*cqs):
    m, r = apply_edits(OntologyModel(), [
        edit("add", "class", label="Organisme"), edit("add", "class", label="Produit"),
        edit("add", "class", label="Personne"), edit("add", "class", label="Contrat"),
        edit("add", "relation", label="propose", domain="ORGANISME", range="PRODUIT"),
        edit("add", "relation", label="souscrit", domain="PERSONNE", range="CONTRAT"),
        edit("add", "relation", label="remplace", domain="CONTRAT", range="CONTRAT"),
        edit("add", "attribute", label="statut", domain="CONTRAT"),
    ], "llm")
    assert all(x.applied for x in r)
    m.cqs = [CQ(id=f"CQ{i}", text="?", kind=kind, anchor=anchor, mapped=True, attributes=attrs,
                steps=[Step(relation=a, direction=b) for a, b in steps])
             for i, (kind, anchor, steps, attrs) in enumerate(cqs, 1)]
    return m


PRODUCTS = ("enumerate", "ORGANISME", [("PROPOSE", "out")], [])
PEOPLE = ("enumerate", "CONTRAT", [("SOUSCRIT", "in")], [])
CONTRACTS = ("enumerate", "PERSONNE", [("SOUSCRIT", "out")], [])
REPLACED_BY = ("enumerate", "CONTRAT", [("REMPLACE", "in")], [])
BY_STATUS = ("enumerate", "CONTRAT", [], ["STATUT"])
LOOKUP = ("lookup", "ORGANISME", [("PROPOSE", "out")], [])


def entries(m):
    return {(e.subject, e.relation, e.target, e.direction) for e in export.catalog(m)[0]}


def test_direction_follows_the_question():
    assert entries(model(PRODUCTS)) == {("ORGANISME", "PROPOSE", "PRODUIT", "forward")}
    assert entries(model(PEOPLE)) == {("PERSONNE", "SOUSCRIT", "CONTRAT", "reverse")}
    assert entries(model(REPLACED_BY)) == {("CONTRAT", "REMPLACE", "CONTRAT", "reverse")}
    assert entries(model(LOOKUP)) == set()


def test_opposite_questions_are_reported_not_hidden():
    found, notes = export.catalog(model(PEOPLE, PEOPLE, CONTRACTS))
    assert [e.direction for e in found] == ["reverse"]
    assert any("CQ3" in n and "CQ1" not in n for n in notes)


def test_tie_falls_back_to_forward_like_the_loader():
    found, notes = export.catalog(model(PEOPLE, CONTRACTS))
    assert found[0].direction == "forward" and any("CQ1" in n for n in notes)


def test_question_without_relation_is_reported():
    found, notes = export.catalog(model(BY_STATUS))
    assert not found and any("CQ1" in n for n in notes)


def test_placeholder_namespace_is_reported():
    cfg = Config(title="t", namespace="http://x#", prefix="x", annotation_namespace=export.PLACEHOLDER)
    assert any("provisoire" in n for n in export.notes(model(PRODUCTS), cfg))


def load_runtime(monkeypatch, name):
    path = RUNTIME / f"{name}.py"
    if not path.exists():
        pytest.skip(f"production {name} not supplied")
    for pkg in ("application", "application.shared", "application.shared.owl"):
        monkeypatch.setitem(sys.modules, pkg, sys.modules.get(pkg) or types.ModuleType(pkg))
    full = f"application.shared.owl.{name}"
    spec = importlib.util.spec_from_file_location(full, path)
    mod = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, full, mod)
    spec.loader.exec_module(mod)
    return mod


def with_subclasses(*cqs):
    m = model(*cqs)
    m, _ = apply_edits(m, [edit("add", "class", label="Contrat santé", parent="CONTRAT"),
                           edit("add", "class", label="Contrat surcomplémentaire", parent="CONTRAT_SANTE"),
                           edit("add", "class", label="Produit santé", parent="PRODUIT"),
                           edit("add", "class", label="Salarié", parent="PERSONNE")], "llm")
    return m


ALL = (PRODUCTS, PEOPLE, PEOPLE, CONTRACTS, REPLACED_BY, BY_STATUS, LOOKUP)


@pytest.mark.parametrize("build", [model, with_subclasses])
def test_real_catalog_loader_reads_exactly_our_catalog(monkeypatch, build):
    loader = load_runtime(monkeypatch, "catalog_schema_loader")
    m = build(*ALL)
    cfg = Config(title="t", namespace="http://x#", prefix="x", annotation_namespace=str(loader.SHARED))
    g = Graph().parse(data=export.to_owl(m, [], cfg), format="xml")
    got = [(s.subject_type, s.relation, s.target_type, s.direction) for s in loader.build_catalog_schemas_from_owl(g)]
    assert set(got) == entries(m) and len(got) == len(set(got)) >= 3


@pytest.mark.parametrize("build", [model, with_subclasses])
def test_real_extraction_loader_accepts_exactly_what_the_trial_accepts(monkeypatch, build):
    load_runtime(monkeypatch, "catalog_schema_loader")
    loader = load_runtime(monkeypatch, "extraction_schema_loader")
    m = build(*ALL)
    g = Graph().parse(data=export.to_owl(m, [], Config(title="t", namespace="http://x#", prefix="x")), format="xml")
    resolver = types.SimpleNamespace(get_type_closure=lambda t: set(m.descendants(t)))
    v = loader.ExtractionSchemaValidator(resolver, loader.build_extraction_schema_from_owl(g))
    for r in m.relations:
        for s in m.classes:
            for t in m.classes:
                ours = r.domain in m.ancestors(s.name) and r.range in m.ancestors(t.name)
                assert v.is_valid(s.name, r.name, t.name) == ours, (s.name, r.name, t.name)


def test_listing_a_superclass_gets_one_entry_per_kind_and_a_warning():
    found, notes = export.catalog(with_subclasses(PRODUCTS))
    assert {e.target for e in found} == {"PRODUIT", "PRODUIT_SANTE"}
    assert any("classes parentes" in n and "CQ1" in n for n in notes)


def test_several_relations_are_not_put_in_the_catalogue():
    two = ("enumerate", "ORGANISME", [("PROPOSE", "out"), ("PROPOSE", "in")], [])
    found, notes = export.catalog(model(two))
    assert not found and any("deux sauts" in n for n in notes)


def test_two_relations_listing_the_same_class_are_reported():
    _, notes = export.catalog(model(CONTRACTS, REPLACED_BY))
    assert any("plusieurs relations" in n and "CQ1" in n and "CQ2" in n for n in notes)


TTL = """@prefix e: <http://s#> . @prefix owl: <http://www.w3.org/2002/07/owl#> . @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> . @prefix vs: <http://www.w3.org/2003/06/sw-vocab-status/ns#> .
e:A a owl:Class . e:B a owl:Class . e:Old a owl:Class ; owl:deprecated true . e:Kept a owl:Class ; owl:deprecated false .
e:Arch a owl:Class ; vs:term_status "archaic" . e:Note a owl:Class ; rdfs:comment "DEPRECATED - use A" .
e:title a rdf:Property ; rdfs:range rdfs:Literal . e:maker a rdf:Property ; rdfs:range e:A . e:any a rdf:Property .
e:offers a owl:ObjectProperty ; rdfs:label "propose" ; rdfs:domain [ owl:unionOf ( e:A e:B ) ] ."""


def test_reference_kinds_unions_and_retired_terms(tmp_path):
    from ontogen.reference import Reference, inference_warnings
    from ontogen.schema import Link
    (tmp_path / "x.ttl").write_text(TTL)
    ref = Reference.load(tmp_path, "fr")
    kinds = {k.split("#")[1]: t.kind for k, t in ref.terms.items()}
    assert kinds == {"A": "class", "B": "class", "Kept": "class", "title": "attribute", "maker": "relation", "any": "property", "offers": "relation"}
    m = model()
    link = Link(element="PROPOSE", iri="http://s#offers", ref_label="propose", relation="narrower")
    assert "« A » ou « B »" in inference_warnings(m, ref, link, [link])[0]
    ok = Link(element="ORGANISME", iri="http://s#B", ref_label="B", relation="narrower")
    assert inference_warnings(m, ref, link, [link, ok]) == []
