"""Model passes over a finished model: labels in both languages, duplicates, and the last review.

The last review runs after the expert's final approval, so that what an expert overlooked does not
reach the published file. It only proposes typed edits; code keeps those that apply cleanly, break
no structure and lose no question, and the expert accepts them (all ticked by default) when publishing.
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Literal

from pydantic import BaseModel

from . import checks, runlog
from .edits import LLM as LLM_ACTOR
from .edits import apply_edits
from .llm import LLM, SchemaError
from .naming import fold
from .schema import LANG_FR, Duplicate, Edit, ElementKind, Fix, OntologyModel, Trial, edit

NAMES = {"fr": "French", "en": "English", "de": "German", "es": "Spanish", "it": "Italian", "nl": "Dutch"}
REVIEWER = "final review"


def outline(m: OntologyModel) -> str:
    """Every element on one line, with both labels and no definition: a whole model in few tokens."""
    def two(e) -> str:
        return e.label + (f" / {e.translation}" if e.translation else "")

    lines = ["CLASSES (name | label / translation | parent)"]
    lines += [f"{c.name} | {two(c)} | {c.parent or '-'}{' [category]' if c.origin == 'category' else ''}" for c in m.classes]
    lines += ["RELATIONS (name | label / translation | domain -> range)"]
    lines += [f"{r.name} | {two(r)} | {r.domain} -> {r.range}" for r in m.relations]
    lines += ["ATTRIBUTES (name | label / translation | class | type)"]
    lines += [f"{a.name} | {two(a)} | {a.domain} | {a.datatype}" for a in m.attributes]
    return "\n".join(lines)


# -- both languages ------------------------------------------------------------

class Wording(BaseModel):
    name: str
    label: str
    synonyms: list[str]
    translation: str
    translation_synonyms: list[str]


class Wordings(BaseModel):
    items: list[Wording]


TRANSLATE = """You give each element of a domain ontology its wording in two languages.
For each element listed (use its exact name):
- label: the label in {lang}. Keep the current label if it is already in {lang}; if it is in {other}, translate it.
- translation: the label in {other} (the current label itself if it was in {other}).
- synonyms: its synonyms in {lang}; translation_synonyms: its synonyms in {other}. Sort the existing
  synonyms by language and do not invent new ones.
Use the domain's usual terms; acronyms used in both languages (TVPI, NAV, EBITDA) stay as they are.
One concept per label, never two joined by "et", "and" or "/"."""


def _unique(words: list[str], exclude: list[str]) -> list[str]:
    seen, out = {fold(x) for x in exclude if x}, []
    for w in words:
        if fold(w) and fold(w) not in seen:
            seen.add(fold(w))
            out.append(w.strip())
    return out


def translate(llm: LLM, m: OntologyModel, lang: str, other: str, only_missing: bool = False) -> tuple[OntologyModel, list[Fix], int]:
    """Fill labels in both languages. Elements not yet validated are reworded directly; for validated ones
    only a missing translation is filled, and a label in the wrong language becomes a proposed fix.
    Returns the model, the proposed fixes and how many elements got a translation."""
    todo = [e for _, e in m.elements() if not (only_missing and e.translation)]
    if not todo:
        return m, [], 0
    log = runlog.of(llm)
    system = TRANSLATE.format(lang=NAMES.get(lang, lang), other=NAMES.get(other, other))
    answers: list[Wording] = []
    size = max(10, llm.batch_lines)
    for n, i in enumerate(range(0, len(todo), size), 1):
        log.info("  libellés en %s et en %s, partie %d sur %d", LANG_FR.get(lang, lang), LANG_FR.get(other, other), n, -(-len(todo) // size))
        user = "ELEMENTS (name | label | synonyms)\n" + "\n".join(
            f"{e.name} | {e.label} | {'; '.join(e.synonyms + e.translation_synonyms)}" for e in todo[i:i + size])
        answers += llm.complete("translate", str(n), system, user, Wordings).items
    fixes, filled = [], 0
    for w in answers:
        found = m.get(w.name)
        if not found or not fold(w.label):
            continue
        kind, e = found
        label = w.label.strip()
        translation = w.translation.strip() if fold(w.translation) != fold(label) else ""
        both = [*e.synonyms, *e.translation_synonyms]
        moved = {fold(x) for x in w.translation_synonyms}
        syn = _unique([*w.synonyms, *[s for s in both if fold(s) not in moved]], [label, translation])
        tsyn = _unique(w.translation_synonyms, [label, translation, *syn])
        if not e.locked:
            change = edit("update", kind, name=e.name, label=label, synonyms=syn, translation=translation, translation_synonyms=tsyn)
            m2, r = apply_edits(m, [change], LLM_ACTOR)
            if r[0].applied:
                m, filled = m2, filled + bool(translation)
            continue
        if not e.translation and translation and fold(label) == fold(e.label):
            e.translation, e.translation_synonyms = translation, _unique([*e.translation_synonyms, *tsyn], [translation])
            filled += 1
        elif fold(label) != fold(e.label):
            fixes.append(Fix(problem="wrong_language", reason=f"« {e.label} » n'est pas en {LANG_FR.get(lang, lang)} : « {label} », avec « {translation or e.label} » en {LANG_FR.get(other, other)}",
                             edit=edit("update", kind, name=e.name, label=label, synonyms=_unique([*e.synonyms], [label, translation]),
                                       translation=translation or e.label, translation_synonyms=tsyn)))
    return m, fixes, filled


# -- duplicates --------------------------------------------------------------------

class Pair(BaseModel):
    kind: ElementKind
    a: str
    b: str
    reason: str


class Pairs(BaseModel):
    pairs: list[Pair]


DUPLICATES = """You look for duplicates in a domain ontology: two elements of the same kind (class, relation
or attribute) that mean the same thing, so that ingestion would split one fact between them. This includes
the same concept worded in two languages ("Rapport" and "Quarterly Report"), an abbreviation and its
expansion, a general wording and a needlessly specific one, and several attributes for one value
(geography, geographic breakdown, region). Not duplicates: a class and its subclass that the documents
distinguish, two different values of the same thing. Use exact names. reason: one short sentence, in French."""


def find_duplicates(llm: LLM, m: OntologyModel) -> list[Duplicate]:
    runlog.of(llm).info("  recherche de doublons")
    out = llm.complete("find_duplicates", "*", DUPLICATES, outline(m), Pairs)
    found = []
    for p in out.pairs:
        a, b = m.get(p.a), m.get(p.b)
        if a and b and a[0] == b[0] == p.kind and p.a != p.b:
            found.append(Duplicate(kind=p.kind, a=p.a, b=p.b, reason=p.reason))
    return found


# -- the last review -----------------------------------------------------------------

class FixDraft(BaseModel):
    problem: Literal["duplicate", "specific_name", "document_section", "period_value", "wrong_language",
                     "empty", "wrong_link", "other"]
    edit: Edit
    reason: str


class FinalDraft(BaseModel):
    fixes: list[FixDraft]


FINAL = """You do the last review of a domain ontology before it is published for knowledge-graph ingestion.
The expert approved it but may have overlooked problems. Propose a correction ONLY for a real problem that
would mislead ingestion or retrieval:
- duplicate: two elements for one concept (also across languages). op=merge, name = the one that disappears,
  merge_into = the one kept (the clearer {lang} label, the more general one).
- specific_name: an element named after one particular fund, company or document: that is data. op=remove.
- document_section: a class for a part or table of a report (overview, key figures, rationale). op=remove,
  unless it holds facts of its own.
- period_value: values reported for a period (net asset value, ratios, performance) stored on a thing whose
  value changes every period. Add ONE dated class (op=add) and move those attributes to it (op=update, domain).
- empty: a category or class that nothing uses and the questions do not need. op=remove.
- wrong_link: a relation whose ends are clearly wrong. op=update domain / range.
- wrong_language: a label not in {lang}. op=update label, with translation = the {other} label.
Each correction is ONE typed edit with exact names; fields that do not change are null. Edits run in the
order given, so do not touch an element that an earlier edit merged or removed. Never reword what is fine,
never add what nothing needs, never remove what a question uses. reason: one sentence for the expert, in {lang}.
An empty list is a fine answer."""


def _trial_summary(t: Trial | None) -> str:
    if not t:
        return ""
    missing = Counter(re.sub(r"^.*'([^']*)' is not an attribute of (\w+).*$", r"\2.\1", v)
                      for v in t.violations if "is not an attribute of" in v)
    lines = [f"TRIAL: {len(t.nodes)} things, {len(t.edges)} links, {len(t.violations)} errors"]
    if t.unused:
        lines.append("never used in the trial: " + ", ".join(t.unused[:25]))
    if missing:
        lines.append("attributes the reader looked for and did not find: " + ", ".join(f"{k} x{n}" for k, n in missing.most_common(12)))
    return "\n".join(lines)


def final_review(llm: LLM, m: OntologyModel, trial: Trial | None, dups: list[Duplicate], lang: str, other: str) -> list[Fix]:
    """Proposed corrections, each checked: it applies, adds no structural error and loses no question."""
    issues = [f"{i.code} {i.element}: {i.message}" for i in checks.lint(m)
              if i.code in ("SPECIFIC_NAME", "EMPTY_CATEGORY", "TWO_CONCEPTS", "NO_EXAMPLE")]
    issues += [f"POSSIBLE_DUPLICATE {d.a} / {d.b}: {d.reason}" for d in checks.duplicates(m, dups)]
    questions = "\n".join(f"{q.id}: {q.text}" for q in m.cqs)
    user = (outline(m) + "\n\nQUESTIONS\n" + questions + ("\n\nFOUND BY THE CHECKS\n" + "\n".join(issues) if issues else "")
            + ("\n\n" + _trial_summary(trial) if trial else ""))
    runlog.of(llm).info("  dernière vérification de %d éléments", len(m.elements()))
    system = FINAL.format(lang=NAMES.get(lang, lang), other=NAMES.get(other, other))
    try:
        drafts = llm.complete("final_review", "*", system, user, FinalDraft).fixes
    except SchemaError as err:  # too much to say within the budget: the checks' own findings still count
        runlog.of(llm).info("  … réponse inutilisable (%s) : seuls les constats des contrôles sont proposés", err)
        drafts = []
    # the checks' own findings that need no judgement, if the model left them out
    touched = {d.edit.name for d in drafts}
    for i in checks.lint(m):
        if i.code in ("SPECIFIC_NAME", "EMPTY_CATEGORY") and i.element not in touched and m.get(i.element):
            drafts.append(FixDraft(problem="specific_name" if i.code == "SPECIFIC_NAME" else "empty", reason=i.message,
                                   edit=edit("remove", m.get(i.element)[0], name=i.element, rationale=i.message)))
    return keep_valid(m, [Fix(problem=d.problem, edit=d.edit, reason=d.reason) for d in drafts])


def keep_valid(m: OntologyModel, fixes: list[Fix]) -> list[Fix]:
    """Fixes that apply one after the other, add no structural error and lose no covered question."""
    def covered(x: OntologyModel) -> set[str]:
        return {c.cq_id for c in checks.coverage(x) if c.status == "covered"}

    kept, current = [], m
    for f in fixes:
        f.edit.rationale = f.edit.rationale or f.reason
        candidate, r = apply_edits(current, [f.edit], REVIEWER, origin="llm")
        if not r[0].applied or checks.errors(candidate) or not covered(current) <= covered(candidate):
            continue
        kept.append(f)
        current = candidate
    return kept


def apply_fixes(m: OntologyModel, fixes: list[Fix], by: str) -> tuple[OntologyModel, list[str]]:
    """Apply the accepted fixes, in order, in the approver's name. Returns the model and what happened."""
    done = []
    for f in fixes:
        if not f.accepted:
            continue
        f.edit.rationale = f.edit.rationale or f.reason
        candidate, r = apply_edits(m, [f.edit], by, origin="llm")
        if r[0].applied and not checks.errors(candidate):
            m = candidate
            done.append(f"appliqué — {r[0].message} : {f.reason}")
        else:
            done.append(f"non appliqué ({r[0].message}) : {f.reason}")
    return m, done
