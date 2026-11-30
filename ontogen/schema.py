"""The single source of truth: everything a project knows lives in `State`."""
from __future__ import annotations

import os
from typing import Literal, Optional

from pydantic import BaseModel, Field

STAGE_FR = {"setup": "Entrées", "vocabulary_review": "Vocabulaire", "categories": "Catégories (en cours)",
            "categories_review": "Catégories principales", "modeling": "Modèle (en cours)", "model_review": "Modèle",
            "trial": "Essai (en cours)", "final_review": "Essai", "checking": "Vérification (en cours)",
            "publish_review": "Vérification finale", "published": "Publié"}
LANG_FR = {"fr": "français", "en": "anglais", "de": "allemand", "es": "espagnol", "it": "italien"}
KIND_FR = {"class": "classe", "relation": "relation", "attribute": "attribut"}
ROLE_FR = {"domain": "le domaine", "range": "la cible", "parent": "le parent"}
Datatype = Literal["string", "integer", "decimal", "boolean", "date", "dateTime"]
TermKind = Literal["class", "relation", "attribute", "instance"]
ElementKind = Literal["class", "relation", "attribute"]
CQKind = Literal["lookup", "enumerate", "aggregate", "text_only"]
Stage = Literal[
    "setup", "vocabulary_review", "categories", "categories_review", "modeling", "model_review",
    "trial", "final_review", "checking", "publish_review", "published"
]
STAGES: tuple[str, ...] = Stage.__args__  # in workflow order


class Evidence(BaseModel):
    doc: str
    page: int
    quote: str
    verified: bool = False  # the quote was found verbatim in the source


class Term(BaseModel):
    id: str
    label: str
    kind: TermKind
    definition: str = ""
    synonyms: list[str] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    cq_ids: list[str] = Field(default_factory=list)
    in_scope: bool = True
    note: str = ""  # why the model kept / excluded it
    origin: Literal["document", "cq", "expert"] = "document"


class Element(BaseModel):
    name: str
    label: str
    definition: str = ""
    synonyms: list[str] = Field(default_factory=list)  # in the project language
    translation: str = ""  # the label in the second language
    translation_synonyms: list[str] = Field(default_factory=list)  # synonyms in the second language
    evidence: list[Evidence] = Field(default_factory=list)
    origin: Literal["document", "cq", "llm", "expert", "category"] = "llm"
    locked: bool = False  # validated by the expert: no model call may change it
    rationale: str = ""


class OntClass(Element):
    parent: Optional[str] = None


class Relation(Element):
    domain: str
    range: str


class Attribute(Element):
    domain: str
    datatype: Datatype = "string"
    allowed_values: list[str] = Field(default_factory=list)


class Category(BaseModel):
    """A main category: a top class the expert approves before the detailed draft."""

    label: str
    definition: str = ""
    synonyms: list[str] = Field(default_factory=list)  # other wordings of the same concept
    examples: list[str] = Field(default_factory=list)  # labels of the terms it covers
    keep: bool = True


class Step(BaseModel):
    relation: str
    direction: Literal["out", "in"]


class CQ(BaseModel):
    id: str
    text: str
    kind: CQKind = "lookup"
    kind_set: bool = False  # chosen by the expert
    anchor: Optional[str] = None
    steps: list[Step] = Field(default_factory=list)
    attributes: list[str] = Field(default_factory=list)
    mapped: bool = False
    note: str = ""


class Rejected(BaseModel):
    kind: ElementKind
    label: str
    reason: str = ""


class OntologyModel(BaseModel):
    classes: list[OntClass] = Field(default_factory=list)
    relations: list[Relation] = Field(default_factory=list)
    attributes: list[Attribute] = Field(default_factory=list)
    cqs: list[CQ] = Field(default_factory=list)
    rejected: list[Rejected] = Field(default_factory=list)
    examples: list[str] = Field(default_factory=list)  # instance names from the vocabulary: never in a label
    kept_apart: list[str] = Field(default_factory=list)  # "A|B": pairs the expert says are not duplicates

    def elements(self) -> list[tuple[str, Element]]:
        return (
            [("class", e) for e in self.classes]
            + [("relation", e) for e in self.relations]
            + [("attribute", e) for e in self.attributes]
        )

    def get(self, name: str) -> Optional[tuple[str, Element]]:
        return next(((k, e) for k, e in self.elements() if e.name == name), None)

    def cls(self, name: Optional[str]) -> Optional[OntClass]:
        return next((c for c in self.classes if c.name == name), None)

    def rel(self, name: str) -> Optional[Relation]:
        return next((r for r in self.relations if r.name == name), None)

    def attr(self, name: str) -> Optional[Attribute]:
        return next((a for a in self.attributes if a.name == name), None)

    def ancestors(self, name: Optional[str]) -> list[str]:
        """`name` followed by its superclasses (cycle-safe)."""
        out: list[str] = []
        while name and name not in out:
            out.append(name)
            c = self.cls(name)
            name = c.parent if c else None
        return out

    def descendants(self, name: str) -> list[str]:
        """`name` and everything below it."""
        return [c.name for c in self.classes if name in self.ancestors(c.name)]

    def related(self, a: Optional[str], b: Optional[str]) -> bool:
        """One class is the other, or a (transitive) subclass of it."""
        return b in self.ancestors(a) or a in self.ancestors(b)


class Edit(BaseModel):
    """One typed change. The only way a model changes, for humans and LLMs alike.

    Optional fields left at None mean "unchanged"; `parent=""` clears the parent.
    No field has a default, so the same class is usable as a strict LLM schema.
    """

    op: Literal["add", "update", "remove", "merge"]
    kind: ElementKind
    name: Optional[str]  # existing local name (update / remove / merge)
    label: Optional[str]
    definition: Optional[str]
    synonyms: Optional[list[str]]
    translation: Optional[str]
    translation_synonyms: Optional[list[str]]
    parent: Optional[str]
    domain: Optional[str]
    range: Optional[str]
    datatype: Optional[Datatype]
    allowed_values: Optional[list[str]]
    merge_into: Optional[str]
    rationale: str


def edit(op: str, kind: str, rationale: str = "", **fields) -> Edit:
    values = {k: None for k in Edit.model_fields}
    values.update(fields, op=op, kind=kind, rationale=rationale)
    return Edit(**values)


class EditResult(BaseModel):
    edit: Edit
    applied: bool
    message: str
    name: str = ""  # local name of the element concerned


class Issue(BaseModel):
    severity: Literal["error", "warning", "info"]
    code: str
    element: str
    message: str


class Coverage(BaseModel):
    cq_id: str
    status: Literal["covered", "gap", "text_only"]
    reason: str = ""
    path: str = ""  # plain-language path shown to the expert
    cypher: str = ""


class Duplicate(BaseModel):
    kind: ElementKind
    a: str
    b: str
    reason: str

    @property
    def key(self) -> str:
        return "|".join(sorted((self.a, self.b)))


class Fix(BaseModel):
    """A correction proposed by the last review before publishing. Applied only if accepted."""

    problem: str
    edit: Edit
    reason: str
    accepted: bool = True


class Link(BaseModel):
    """A proposed connection to a standard ontology term. Emitted only if accepted."""

    element: str
    iri: str
    ref_label: str
    ref_definition: str = ""
    relation: Literal["equivalent", "narrower"]
    rationale: str = ""
    warnings: list[str] = Field(default_factory=list)
    decision: Literal["pending", "accepted", "refused"] = "pending"


class Fact(BaseModel):
    """A trial node."""

    id: str
    cls: str
    name: str
    attributes: dict[str, str] = Field(default_factory=dict)
    evidence: list[Evidence] = Field(default_factory=list)


class Edge(BaseModel):
    source: str
    relation: str
    target: str


class Unmapped(BaseModel):
    statement: str
    reason: str
    doc: str


class TrialAnswer(BaseModel):
    cq_id: str
    status: Literal["answered", "no_data", "gap", "text_only"]
    rows: int = 0
    sample: list[str] = Field(default_factory=list)
    reason: str = ""


class Trial(BaseModel):
    nodes: list[Fact] = Field(default_factory=list)
    edges: list[Edge] = Field(default_factory=list)
    violations: list[str] = Field(default_factory=list)
    unmapped: list[Unmapped] = Field(default_factory=list)
    unused: list[str] = Field(default_factory=list)
    answers: list[TrialAnswer] = Field(default_factory=list)


class Chunk(BaseModel):
    id: str
    doc: str
    page: int  # first page
    text: str


def default_annotation_namespace() -> str:
    return os.getenv("ONTOLOGY_ANNOTATION_NAMESPACE") or "http://example.org/ontology/shared#"


class Config(BaseModel):
    title: str
    namespace: str  # must end with '#'
    prefix: str
    language: str = "fr"
    second_language: str = ""  # labels are also given in it; empty = English, or French for an English project
    annotation_namespace: str = Field(default_factory=default_annotation_namespace)


def other_language(cfg: "Config") -> str:
    return cfg.second_language or ("fr" if cfg.language == "en" else "en")


class State(BaseModel):
    config: Config
    stage: Stage = "setup"
    questions: list[CQ] = Field(default_factory=list)  # as supplied, unmapped
    chunks: list[Chunk] = Field(default_factory=list)
    terms: list[Term] = Field(default_factory=list)
    model: OntologyModel = Field(default_factory=OntologyModel)
    categories: list[Category] = Field(default_factory=list)
    unmodelled: list[str] = Field(default_factory=list)  # approved terms the draft left out
    model_notes: list[str] = Field(default_factory=list)  # what the automatic checks of the draft changed
    links: list[Link] = Field(default_factory=list)
    trial: Optional[Trial] = None
    trial_signature: str = ""  # structure of the model the trial ran on
    duplicates: list[Duplicate] = Field(default_factory=list)  # found by the model, besides those found by code
    fixes: list[Fix] = Field(default_factory=list)  # proposed by the final review
    final_notes: list[str] = Field(default_factory=list)
    revision: int = 0
    approvals: dict[str, str] = Field(default_factory=dict)
