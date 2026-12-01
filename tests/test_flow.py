import json

import pytest
from fastapi.testclient import TestClient
from rdflib import OWL, RDF, RDFS, Graph, Literal, Namespace, URIRef

from ontogen import checks, export, project
from ontogen.cli import advance
from ontogen.edits import apply_edits
from ontogen.naming import fold, local_name
from ontogen.parsing import ParseError, chunk_document, parse_questions
from ontogen.project import Project, WorkflowError, create_demo
from ontogen.schema import CQ, Config, OntologyModel, Step, Term, edit

NS = Namespace("http://example.org/ontology/mediatheque#")


@pytest.fixture
def demo(tmp_path):
    return create_demo(tmp_path)


def to(p, stage):
    while p.state.stage != stage:
        if p.state.stage in project.REVIEWS:
            p.approve("Expert")
        else:
            advance(p)
    return p


def base():
    m, r = apply_edits(OntologyModel(), [
        edit("add", "class", label="Contrat"), edit("add", "class", label="Contrat santé", parent="CONTRAT"),
        edit("add", "class", label="Garantie"),
        edit("add", "relation", label="couvre", domain="CONTRAT", range="GARANTIE"),
        edit("add", "attribute", label="date d'effet", domain="CONTRAT", datatype="date"),
    ], "llm")
    assert all(x.applied for x in r)
    return m


# -- vocabulary ---------------------------------------------------------------

def test_vocabulary_keeps_everything_and_checks_quotes(demo):
    advance(demo)
    terms = {t.label: t for t in demo.state.terms}
    assert "Lecteur inscrit" in terms["Adhérent"].synonyms
    assert terms["Adhérent"].evidence[0].verified
    forgotten = terms["Bibliothécaire"]  # the consolidation answer dropped it
    assert not forgotten.in_scope and "vérifier" in forgotten.note
    assert not forgotten.evidence[0].verified  # and its quote was invented
    assert terms["Auteur"].origin == "cq"


def test_expert_vocabulary_edits(demo):
    advance(demo)
    terms = [t.model_copy(deep=True) for t in demo.state.terms]
    terms[3].in_scope = True
    demo.update_terms(terms + [Term(id="X1", label="Salle", kind="class", origin="expert")], "Expert")
    assert Project(demo.dir).state.terms[-1].label == "Salle"
    with pytest.raises(WorkflowError):
        demo.update_terms(terms + [terms[0]], "Expert")


# -- modelling ----------------------------------------------------------------

def test_model_guards(demo):
    to(demo, "model_review")
    m = demo.state.model
    assert m.cls("FILM").parent == "OUVRAGE"
    assert m.cls("OUVRAGE").parent is None  # an approved category cannot be moved by a model
    assert not m.rel("GERE_PAR")  # range was not an approved class
    assert m.cls("ADHERENT").parent == "PERSONNE" and m.cls("PERSONNE").origin == "category"
    cov = {c.cq_id: c for c in checks.coverage(m)}
    assert cov["CQ2"].status == "covered" and m.rel("INCLUT").origin == "cq"
    assert cov["CQ3"].status == "covered"  # first path had the wrong direction, second accepted
    assert cov["CQ6"].status == "text_only"
    assert demo.state.unmodelled == ["cote"]
    refused = [h for h in demo.history() if h["action"] == "propose_model"][0]["refused"]
    assert any("validé" in x for x in refused)
    notes = " ".join(demo.state.model_notes)
    assert "Bibliothécaire (1)" in notes and "« sans exemple »" in notes


def test_stops_cannot_be_skipped(demo):
    with pytest.raises(WorkflowError):
        demo.propose_model()
    advance(demo)
    for action in (demo.propose_model, demo.run_trial, demo.propose_links):
        with pytest.raises(WorkflowError):
            action()
    with pytest.raises(WorkflowError):
        demo.approve("  ")
    with pytest.raises(WorkflowError):
        demo.approve("llm")


def test_expert_decisions_survive_a_redraft(demo):
    to(demo, "model_review")
    demo.apply([
        edit("update", "class", name="SERVICE", definition="Définition de l'expert."),
        edit("remove", "class", name="FILM", rationale="hors périmètre"),
    ], "Expert")
    demo.propose_model()
    m = demo.state.model
    assert m.cls("SERVICE").definition == "Définition de l'expert."
    assert not m.cls("FILM")


def test_expert_question_type_survives_a_redraft(demo):
    to(demo, "model_review")
    demo.set_question_kind("CQ4", "enumerate", "Expert")
    demo.propose_model()
    assert next(q for q in demo.state.model.cqs if q.id == "CQ4").kind == "enumerate"
    assert any(e.relation == "POSSEDE_EXEMPLAIRE" for e in export.catalog(demo.state.model)[0])
    with pytest.raises(WorkflowError):
        demo.set_question_kind("CQ4", "x", "Expert")


def test_llm_cannot_touch_validated_elements():
    m, _ = apply_edits(base(), [edit("update", "class", name="GARANTIE", definition="x")], "Expert")
    m2, r = apply_edits(m, [
        edit("update", "class", name="GARANTIE", definition="y"),
        edit("remove", "class", name="GARANTIE"),
        edit("merge", "class", name="CONTRAT", merge_into="GARANTIE"),
    ], "llm")
    assert not any(x.applied for x in r) and m2 == m
    # removing a class must not cascade into something validated either
    m, _ = apply_edits(base(), [edit("update", "relation", name="COUVRE", definition="x")], "Expert")
    _, r = apply_edits(m, [edit("remove", "class", name="CONTRAT")], "llm")
    assert not r[0].applied


# -- edits --------------------------------------------------------------------

def test_merge_rewrites_everything():
    m = base()
    m, _ = apply_edits(m, [edit("add", "class", label="Police"),
                           edit("add", "relation", label="couvre", domain="POLICE", range="GARANTIE")], "llm")
    m.cqs = [CQ(id="Q", text="?", kind="enumerate", anchor="POLICE", mapped=True,
                steps=[Step(relation="POLICE_COUVRE", direction="out")])]
    m, r = apply_edits(m, [edit("merge", "class", name="POLICE", merge_into="CONTRAT")], "Expert")
    assert r[0].applied and "Police" in m.cls("CONTRAT").synonyms
    assert [x.name for x in m.relations] == ["COUVRE"]
    assert checks.check_cq(m, m.cqs[0]).status == "covered"


def test_merge_parent_into_child_has_no_cycle():
    m, r = apply_edits(base(), [edit("merge", "class", name="CONTRAT", merge_into="CONTRAT_SANTE")], "Expert")
    assert r[0].applied and not checks.errors(m)
    assert m.rel("COUVRE").domain == "CONTRAT_SANTE"


def test_remove_class_cascades_and_reparents():
    m, r = apply_edits(base(), [edit("remove", "class", name="CONTRAT")], "Expert")
    assert r[0].applied and not m.relations and not m.attributes
    assert m.cls("CONTRAT_SANTE").parent is None and not checks.errors(m)
    _, r = apply_edits(m, [edit("add", "class", label="contrat")], "llm")
    assert not r[0].applied  # rejected by the expert


def test_refused_edits_change_nothing():
    m = base()
    for e in (edit("add", "class", label="contrat"), edit("add", "class", label=" "),
              edit("update", "class", name="CONTRAT", parent="CONTRAT_SANTE"),
              edit("add", "relation", label="x", domain="CONTRAT", range="ABSENT"),
              edit("add", "attribute", label="Date d’effet", domain="CONTRAT_SANTE"),
              edit("merge", "class", name="CONTRAT", merge_into="CONTRAT"),
              edit("remove", "class", name="ABSENT")):
        m2, r = apply_edits(m, [e], "Expert")
        assert not r[0].applied and m2 == m, e


def test_names_are_unique_across_kinds():
    m, _ = apply_edits(base(), [edit("add", "attribute", label="date d'effet", domain="GARANTIE"),
                                edit("add", "relation", label="garantie", domain="CONTRAT", range="GARANTIE")], "llm")
    names = [e.name for _, e in m.elements()]
    assert len(names) == len(set(names)) and "GARANTIE_DATE_D_EFFET" in names


# -- coverage -----------------------------------------------------------------

@pytest.mark.parametrize("cq,ok", [
    (dict(anchor="CONTRAT_SANTE", steps=[("COUVRE", "out")]), True),  # inherited
    (dict(anchor="GARANTIE", steps=[("COUVRE", "in")], attributes=["DATE_D_EFFET"]), True),
    (dict(anchor="GARANTIE", steps=[("COUVRE", "out")]), False),
    (dict(anchor="GARANTIE", attributes=["DATE_D_EFFET"]), False),
    (dict(anchor="CONTRAT"), False),
    (dict(anchor=None), False),
])
def test_coverage(cq, ok):
    cq["steps"] = [Step(relation=r, direction=d) for r, d in cq.get("steps", [])]
    c = checks.check_cq(base(), CQ(id="Q", text="?", mapped=True, **cq))
    assert (c.status == "covered") == ok, c.reason
    assert bool(c.cypher) == ok


def test_question_edit_with_its_own_name_is_followed():
    from ontogen.modeling import CQMapping, _try
    m = base()
    m.cqs = [CQ(id="Q", text="?")]
    e = edit("add", "relation", name="MON_NOM", label="est garanti par", domain="CONTRAT", range="GARANTIE")
    ans = CQMapping(kind="enumerate", anchor="Contrat", steps=[Step(relation="MON_NOM", direction="out")], attributes=[], edits=[e], note="")
    got, _, reason = _try(m, m.cqs[0], ans)
    assert got, reason
    assert got.cqs[0].steps[0].relation == "EST_GARANTI_PAR" and got.cqs[0].anchor == "CONTRAT"


def test_kind_of_versus_linked_to():
    from ontogen.modeling import EditList, refine_hierarchy

    class Fake:
        def complete(self, *a):
            return EditList(edits=[edit("update", "class", name="GARANTIE", parent="CONTRAT")])

    m, r = refine_hierarchy(Fake(), base(), "fr")
    assert m.cls("GARANTIE").parent is None and not r[0].applied
    m, _ = apply_edits(m, [edit("update", "class", name="GARANTIE", parent="CONTRAT")], "Expert")
    assert "KIND_OR_LINK" in {i.code for i in checks.lint(m)}


# -- trial, links, export -----------------------------------------------------

def test_trial_and_links(demo):
    to(demo, "final_review")
    t = demo.state.trial
    a = {x.cq_id: x for x in t.answers}
    assert a["CQ4"].status == "answered" and a["CQ4"].rows == 3  # via LIVRE and FILM
    assert a["CQ1"].rows == 1  # 'trente' is not a decimal
    assert a["CQ5"].status == "no_data" and "Adhérent" in a["CQ5"].reason
    assert a["CQ6"].status == "text_only"
    assert len(t.violations) == 2 and len(t.unmapped) == 2 and "EMPRUNT" in t.unused
    links = {x.element: x for x in demo.state.links}
    assert set(links) == {"OUVRAGE", "INCLUT"}  # the invented IRI was dropped
    assert "Organisation" in links["INCLUT"].warnings[0]


def test_structural_change_requires_a_new_trial(demo):
    to(demo, "final_review")
    demo.apply([edit("update", "class", name="SERVICE", definition="Autre.")], "Expert")
    assert not demo.stale
    demo.apply([edit("add", "attribute", label="durée", domain="EMPRUNT", datatype="integer")], "Expert")
    with pytest.raises(WorkflowError, match="essai"):
        demo.approve("Expert")
    demo.run_trial()
    demo.approve("Expert")
    to(demo, "published")


def test_export(demo):
    to(demo, "final_review")
    demo.decide_link("OUVRAGE", "accepted", "Expert")
    demo.approve("Expert")
    advance(demo)
    files = {f.name: f for f in demo.approve("Expert")}
    text = files["mediatheque.owl"].read_text()
    g = Graph().parse(data=text, format="xml")
    shared = Namespace(demo.state.config.annotation_namespace)
    assert (NS.OUVRAGE, OWL.equivalentClass, URIRef("http://example.org/standard#Work")) in g
    assert (NS.INCLUT, RDFS.subPropertyOf, None) not in g  # pending links are never emitted
    assert not [s for s in g.subjects(None, None) if "standard#" in str(s)]
    for prop in (OWL.ObjectProperty, OWL.DatatypeProperty):
        for p in g.subjects(RDF.type, prop):
            assert len(list(g.objects(p, RDFS.domain))) == len(list(g.objects(p, RDFS.range))) == 1
            assert (p, shared.extractable, Literal("true")) in g
    assert (NS.A_POUR_AUTEUR, shared.catalogDirection, Literal("reverse")) in g
    assert text == export.to_owl(demo.state.model, demo.state.links, demo.state.config)
    names = {str(s).split("#")[1] for s in g.subjects(RDF.type, None) if str(s).startswith(str(NS))}
    assert names == {e.name for _, e in demo.state.model.elements()}
    assert json.loads(files["extraction_schema.json"].read_text())["classes"]
    assert "CQ5" in files["report.md"].read_text()


def test_ambiguous_alias_is_withheld():
    m, _ = apply_edits(base(), [edit("update", "class", name="GARANTIE", synonyms=["Contrat", "Couverture"])], "Expert")
    alias, notes = export.aliases(m)
    assert alias["GARANTIE"] == [("Couverture", "")] and notes


def test_reopen_and_republish(demo):
    to(demo, "published")
    with pytest.raises(WorkflowError):
        demo.apply([edit("add", "class", label="Salle")], "Expert")
    demo.reopen("model_review", "Expert")
    assert set(demo.state.approvals) == {"vocabulary_review", "categories_review"}
    demo.apply([edit("add", "class", label="Salle")], "Expert")
    to(demo, "published")
    assert "SALLE" in (demo.dir / "output" / "mediatheque.owl").read_text()


def test_concurrent_change_is_detected(demo):
    advance(demo)
    other = Project(demo.dir)
    ids = {t.label: t.id for t in demo.state.terms}
    demo.merge_terms(ids["Film"], ids["Livre"], "A")
    with pytest.raises(WorkflowError, match="modifié ailleurs"):
        other.merge_terms(ids["Film"], ids["Livre"], "B")


# -- inputs -------------------------------------------------------------------

def test_names():
    assert local_name("Contrat d'adhésion") == "CONTRAT_D_ADHESION"
    assert local_name("estÉcritPar") == "EST_ECRIT_PAR" and fold("estEcritPar") == fold("est écrit par")
    assert local_name("SIRET") == "SIRET"
    assert local_name("3e tiers") == "N_3E_TIERS"
    assert fold("L’Adhérent") == fold("adherent")


def test_questions():
    assert [q.text for q in parse_questions("q.txt", "# t\n1. A ?\n- B ?\n\nCQ3: C ?\n2024 est-il B ?")] == ["A ?", "B ?", "C ?", "2024 est-il B ?"]
    assert parse_questions("q.csv", "id;question\nX1;A, b ?\n")[0].id == "X1"
    for bad in ("", "# only\n"):
        with pytest.raises(ParseError):
            parse_questions("q.txt", bad)


def test_chunks_lose_nothing():
    text = "\n\n".join(f"p{i} " + "mot " * 400 for i in range(20)) + "\n\n" + "x" * 30000
    chunks = chunk_document("d", [(1, text)])
    assert "".join("".join(c.text.split()) for c in chunks) == "".join(text.split())
    assert all(len(c.text) <= 12_100 for c in chunks)


def test_project_names_cannot_escape(tmp_path):
    cfg = Config(title="t", namespace="http://x#", prefix="x")
    for bad in ("../x", "a/b", "", ".", "A"):
        with pytest.raises(WorkflowError):
            Project.create(bad, cfg, tmp_path)
    with pytest.raises(WorkflowError):
        Project.create("ok", Config(title="t", namespace="http://x", prefix="x"), tmp_path)


def test_api(tmp_path, monkeypatch):
    monkeypatch.setattr(project, "ROOT", tmp_path)
    from ontogen.api import app
    c = TestClient(app)
    assert c.post("/demo").status_code == 201
    url = "/projects/demo-mediatheque"
    assert c.post(f"{url}/approve", json={"by": "E"}).status_code == 409
    assert c.get(f"{url}/owl").status_code == 409
    for _ in range(5):
        assert c.post(f"{url}/run").status_code == 200
        r = c.post(f"{url}/approve", json={"by": "E"})
        assert r.status_code == 200, r.text
    assert r.json()["state"]["stage"] == "published"
    assert "owl:Class" in c.get(f"{url}/owl").text
    c.post(f"{url}/reopen", json={"by": "E", "stage": "model_review"})
    preview = c.post(f"{url}/instruct", json={"text": "x"}).json()
    assert preview[0]["applied"]
    assert c.get(url).json()["state"]["model"]["attributes"].__len__() == 2  # preview changed nothing
    r = c.post(f"{url}/edits", json={"by": "E", "edits": [preview[0]["edit"]]})
    assert r.json()[0]["applied"]


def test_two_relations_for_one_idea_are_flagged():
    m, _ = apply_edits(base(), [edit("add", "relation", label="garantit", domain="CONTRAT_SANTE", range="GARANTIE")], "llm")
    assert "SAME_ENDS" in {i.code for i in checks.lint(m) if i.severity == "warning"}


# -- categories, class check, relations from facts ------------------------------

class Canned:
    """Answers by task, for the steps that the demo does not exercise."""
    workers, batch_lines, log = 1, 50, None

    def __init__(self, **answers):
        self.answers = answers

    def complete(self, task, key, system, user, schema):
        return schema.model_validate(self.answers[task])


def test_categories_are_reviewed_then_become_validated_top_classes(demo):
    to(demo, "categories_review")
    cats = [c.model_copy() for c in demo.state.categories]
    assert len(cats) == 7  # the duplicate wording was dropped
    assert "Adhérent" in cats[0].examples
    assert (cats[1].label, cats[1].synonyms) == ("Ouvrage", ["œuvre"])  # one concept per label
    with pytest.raises(WorkflowError):
        demo.update_categories(cats + [cats[0]], "Expert")
    cats[5].keep = False  # Service
    demo.update_categories(cats, "Expert")
    demo.approve("Expert")
    m = demo.state.model
    assert m.cls("PERSONNE").locked and not m.cls("SERVICE")


def test_class_check_turns_values_and_roles_into_what_they_are():
    from ontogen.modeling import audit
    m, _ = apply_edits(OntologyModel(), [
        edit("add", "class", label="Fonds"), edit("add", "class", label="Société"),
        edit("add", "class", label="Secteur", definition="Secteur d'activité d'une société."),
        edit("add", "class", label="Portefeuille actuel", definition="Sociétés détenues par un fonds."),
        edit("add", "class", label="Chiffres clés"), edit("add", "class", label="Catégorie"),
        edit("add", "class", label="Sous-catégorie", parent="CATEGORIE"),
    ], "llm")
    V = lambda n, v, **k: {"name": n, "verdict": v, "target": None, "label": None, "other_end": None,
                           "allowed_values": [], "reason": "r", **k}
    llm = Canned(audit_classes={"verdicts": [
        V("SECTEUR", "value", target="SOCIETE", label="secteur", allowed_values=["IT", "Santé"]),
        V("PORTEFEUILLE_ACTUEL", "role", target="FONDS", other_end="SOCIETE", label="détient"),
        V("CHIFFRES_CLES", "section"), V("CATEGORIE", "value", target="SOCIETE"),
        V("FONDS", "duplicate", target="NOWHERE"),
    ]})
    m, results, notes = audit(llm, m, "fr")
    assert [c.name for c in m.classes] == ["FONDS", "SOCIETE", "CATEGORIE", "SOUS_CATEGORIE"]
    a = next(a for a in m.attributes if a.label == "secteur")
    assert (a.domain, a.allowed_values) == ("SOCIETE", ["IT", "Santé"])
    r = m.relations[0]
    assert (r.label, r.domain, r.range) == ("détient", "FONDS", "SOCIETE")
    assert any("gardée car elle a des sous-classes" in n for n in notes)
    assert m.cls("FONDS")  # a merge into an unknown class changes nothing


def test_relations_need_an_example_and_cover_every_example():
    from ontogen import facts
    from ontogen.schema import Chunk
    m, _ = apply_edits(OntologyModel(), [
        edit("add", "class", label="Organisation"), edit("add", "class", label="Fonds", parent="ORGANISATION"),
        edit("add", "class", label="Banque", parent="ORGANISATION"), edit("add", "class", label="Société"),
    ], "llm")
    chunk = Chunk(id="d#1", doc="d", page=1, text="Le fonds Alpha investit dans Beta. La banque Gamma investit dans Delta.")
    F = lambda s, sc, o, oc, q: {"subject": s, "subject_class": sc, "predicate": "investit dans", "object": o,
                                  "object_class": oc, "quote": q}
    llm = Canned(
        extract_facts={"facts": [F("Alpha", "FONDS", "Beta", "Société", "Le fonds Alpha investit dans Beta."),
                                 F("Gamma", "BANQUE", "Delta", "SOCIETE", "La banque Gamma investit dans Delta."),
                                 F("Alpha", "FONDS", "Omega", "Personne", "x")]},
        group_relations={"relations": [
            {"label": "investit dans", "definition": "", "domain": "FONDS", "range": "SOCIETE", "predicate_ids": ["P1"], "term_ids": ["T1"]},
            {"label": "est détenu par", "definition": "", "domain": "SOCIETE", "range": "FONDS", "predicate_ids": [], "term_ids": []},
        ]})
    m, _, used, notes = facts.relations(llm, m, [chunk], [Term(id="T1", label="investit dans", kind="relation")], "fr")
    assert [(r.name, r.domain, r.range) for r in m.relations] == [("INVESTIT_DANS", "ORGANISATION", "SOCIETE")]
    assert all(v.verified for v in m.relations[0].evidence) and used == {"T1"}
    assert any("Personne (1)" in n for n in notes) and any("« est détenu par »" in n for n in notes)
    assert not [i for i in checks.lint(m) if i.code == "NO_EXAMPLE"]


def test_two_concepts_in_one_label_are_split_into_label_and_synonyms(demo):
    from ontogen.naming import split_label
    assert split_label("Document et rapport") == ("Document", ["rapport"])
    assert split_label("Fund / Fonds") == ("Fund", ["Fonds"])
    assert split_label("Chiffre d'affaires") == ("Chiffre d'affaires", [])
    to(demo, "model_review")
    m = demo.state.model
    assert m.cls("LIVRE").label == "Livre" and "roman" in m.cls("LIVRE").synonyms
    m2, _ = apply_edits(m, [edit("add", "class", label="Actif et participation")], "Expert")
    assert [i.element for i in checks.lint(m2) if i.code == "TWO_CONCEPTS"] == ["ACTIF_ET_PARTICIPATION"]


# -- two languages, duplicates, last review --------------------------------------

def test_labels_in_both_languages_are_tagged_in_the_owl_file(demo):
    to(demo, "published")
    m = demo.state.model
    assert (m.cls("LIVRE").translation, m.cls("LIVRE").translation_synonyms) == ("Book", ["novel"])
    g = Graph().parse(demo.dir / "output" / "mediatheque.owl")
    SKOS = Namespace("http://www.w3.org/2004/02/skos/core#")
    assert {(str(x), x.language) for x in g.objects(NS.LIVRE, RDFS.label)} == {("Livre", "fr"), ("Book", "en")}
    assert {(str(x), x.language) for x in g.objects(NS.LIVRE, SKOS.altLabel)} == {("roman", "fr"), ("novel", "en")}
    assert (NS.SERVICE, RDFS.label, Literal("Service", lang="en")) not in g  # same word: one label is enough


def test_wrong_language_on_a_validated_element_becomes_a_proposed_fix():
    from ontogen import review
    m, _ = apply_edits(OntologyModel(), [edit("add", "class", label="Quarterly Report"), edit("add", "class", label="Fonds")], "Expert")
    W = lambda n, l, t: {"name": n, "label": l, "synonyms": [], "translation": t, "translation_synonyms": []}
    llm = Canned(translate={"items": [W("QUARTERLY_REPORT", "Rapport trimestriel", "Quarterly Report"), W("FONDS", "Fonds", "Fund")]})
    m2, fixes, filled = review.translate(llm, m, "fr", "en")
    assert m2.cls("FONDS").translation == "Fund" and filled == 1  # missing translation: filled
    assert m2.cls("QUARTERLY_REPORT").label == "Quarterly Report"  # validated: not changed behind the expert's back
    assert [(f.problem, f.edit.label, f.edit.translation) for f in fixes] == [("wrong_language", "Rapport trimestriel", "Quarterly Report")]


def test_duplicates_are_found_shown_and_can_be_kept_apart(demo):
    to(demo, "model_review")
    found = {(d.a, d.b) for d in demo.duplicates()}
    assert ("AUTEUR", "PERSONNE") in found and ("AUTEUR", "SOUSCRIT") not in found  # a pair of two kinds is ignored
    demo.keep_apart("PERSONNE", "AUTEUR", "Expert")
    assert ("AUTEUR", "PERSONNE") not in {(d.a, d.b) for d in demo.duplicates()}
    m, _ = apply_edits(base(), [edit("add", "attribute", label="date d'effet du contrat", domain="CONTRAT_SANTE", datatype="date"),
                                edit("add", "attribute", label="TVPI", domain="CONTRAT"), edit("add", "attribute", label="TV I", domain="CONTRAT"),
                                edit("add", "relation", label="protège", domain="CONTRAT", range="GARANTIE")], "llm")
    pairs = {(d.kind, d.a, d.b) for d in checks.duplicates(m)}
    assert ("attribute", "DATE_D_EFFET", "DATE_D_EFFET_DU_CONTRAT") in pairs
    assert ("attribute", "TVPI", "TV_I") in pairs and ("relation", "COUVRE", "PROTEGE") in pairs


def test_specific_names_and_empty_categories_are_flagged():
    m, _ = apply_edits(OntologyModel(), [edit("add", "class", label="Fonds"),
                                         edit("add", "attribute", label="ESF V commitment", domain="FONDS"),
                                         edit("add", "attribute", label="part détenue par Ventech", domain="FONDS")], "llm")
    m, _ = apply_edits(m, [edit("add", "class", label="Marché")], "Expert", origin="category")
    m.examples = ["Ventech"]
    codes = {(i.code, i.element) for i in checks.lint(m)}
    assert {("SPECIFIC_NAME", "ESF_V_COMMITMENT"), ("SPECIFIC_NAME", "PART_DETENUE_PAR_VENTECH"), ("EMPTY_CATEGORY", "MARCHE")} <= codes


def test_last_review_keeps_only_safe_fixes_and_applies_the_accepted_ones(demo):
    to(demo, "publish_review")
    fixes = demo.state.fixes
    assert [f.edit.name for f in fixes] == ["FORMULE"]  # removing SERVICE would lose CQ2: dropped
    demo.approve("Expert", accepted=[])
    assert "tarif annuel" not in demo.state.model.cls("FORMULE").definition  # unticked: not applied
    demo.reopen("final_review", "Expert")
    to(demo, "published")
    m = demo.state.model
    assert "tarif annuel" in m.cls("FORMULE").definition
    assert "Dernière vérification avant publication" in (demo.dir / "output" / "report.md").read_text()


def test_background_jobs_through_the_api(tmp_path, monkeypatch):
    import time
    monkeypatch.setattr(project, "ROOT", tmp_path)
    for k in ("ONTOGEN_TASKS_QUEUE", "ONTOGEN_WORKER_URL"):
        monkeypatch.delenv(k, raising=False)
    from ontogen.api import app
    c = TestClient(app)
    c.post("/demo")
    url = "/projects/demo-mediatheque"
    assert c.post(f"{url}/jobs", json={"step": "vocabulary"}).status_code == 202
    for _ in range(100):
        j = c.get(f"{url}/job").json()
        if j["job"]["status"] in ("done", "failed"):
            break
        time.sleep(0.05)
    assert j["job"]["status"] == "done" and any("Lecture des documents" in x for x in j["log"])
    view = c.get(url).json()
    assert view["state"]["stage"] == "vocabulary_review" and view["job"]["status"] == "done"
    assert c.get("/projects").json()[0]["title"] == "Médiathèque (démo)"
    r = c.post("/projects", json={"title": "Santé collective"})
    assert r.status_code == 201 and r.json()["name"] == "sante_collective"
    # the worker endpoint, as Cloud Tasks calls it
    p = Project.open("sante_collective", tmp_path)
    from ontogen import tasks
    tasks.write(p.dir, tasks.Job(id="j1", step="links", label="x", queued_at="now"))
    assert c.post("/tasks/run", json={"project": "sante_collective", "step": "links", "job": "nope"}).status_code == 404
    assert c.post("/tasks/run", json={"project": "sante_collective", "step": "links", "job": "j1"}).json()["status"] == "failed"


def test_every_step_has_help():
    from ontogen import help
    from ontogen.schema import STAGES
    assert all(help.page(x) for x in STAGES if x.endswith("review") or x in ("setup", "published"))


def test_creating_a_project_needs_only_a_title(tmp_path, monkeypatch):
    monkeypatch.setattr(project, "ROOT", tmp_path)
    from ontogen.api import app
    c = TestClient(app)
    r = c.post("/projects", json={"title": "Mon domaine", "name": "Reporting Fonds 2026 !"})
    assert r.status_code == 201 and r.json()["name"] == "reporting_fonds_2026"
    assert r.json()["state"]["config"]["namespace"] == "http://example.org/ontology/reporting_fonds_2026#"
    r = c.post("/projects", json={"title": "  "})
    assert r.status_code == 409 and r.json()["detail"] == "donnez un nom au domaine"


def test_a_failing_step_is_reported_and_logged(tmp_path, monkeypatch):
    import time
    monkeypatch.setattr(project, "ROOT", tmp_path)
    for k in ("ONTOGEN_TASKS_QUEUE", "ONTOGEN_WORKER_URL"):
        monkeypatch.delenv(k, raising=False)
    from ontogen.api import app
    c = TestClient(app)
    c.post("/demo")
    (tmp_path / "demo-mediatheque" / "replay.txt").write_text(str(tmp_path / "nowhere"))
    c.post("/projects/demo-mediatheque/jobs", json={"step": "vocabulary"})
    for _ in range(100):
        j = c.get("/projects/demo-mediatheque/job").json()
        if j["job"]["status"] in ("done", "failed"):
            break
        time.sleep(0.05)
    assert j["job"]["status"] == "failed" and "pas de réponse enregistrée" in j["job"]["error"]
    assert any("arrêt après" in line for line in j["log"])
