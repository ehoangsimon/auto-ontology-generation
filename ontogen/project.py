"""Project service: the whole workflow behind one class.

The CLI, the REST API and the Streamlit app are thin shells over it; the production
Angular page would call the same operations through the API.

setup -> [vocabulary_review] -> categories -> [categories_review] -> modeling -> [model_review]
      -> trial -> [final_review] -> checking -> [publish_review] -> published
Stages in brackets wait for the expert.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import get_args

from . import checks, export, modeling, parsing, reference, review, trial, vocabulary
from .edits import apply_edits
from .llm import LLM, make_llm, provider
from .schema import LANG_FR, STAGE_FR, STAGES, Category, CQKind, Config, Edit, EditResult, State, Term, other_language

ROOT = Path(os.getenv("ONTOGEN_PROJECTS", "projects"))
REFERENCE = Path(os.getenv("ONTOGEN_REFERENCE", "reference"))
REVIEWS = ("vocabulary_review", "categories_review", "model_review", "final_review", "publish_review")
EDITABLE = ("model_review", "final_review")


class WorkflowError(RuntimeError):
    """The requested action is not allowed now. The message is meant for the user."""


def signature(state: State) -> str:
    m = state.model
    parts = (
        [(c.name, c.parent) for c in m.classes]
        + [(r.name, r.domain, r.range) for r in m.relations]
        + [(a.name, a.domain, a.datatype, a.allowed_values) for a in m.attributes]
        + [q.model_dump(exclude={"note"}) for q in m.cqs]
    )
    return hashlib.sha256(json.dumps(sorted(map(str, parts))).encode()).hexdigest()


def list_projects(root: Path | None = None) -> list[str]:
    root = root or ROOT
    return sorted(p.parent.name for p in root.glob("*/state.json"))


class Project:
    def __init__(self, directory: Path, llm: LLM | None = None):
        self.dir = Path(directory)
        self.state = State.model_validate_json((self.dir / "state.json").read_text(encoding="utf-8"))
        self._llm = llm

    # -- lifecycle ---------------------------------------------------------
    @classmethod
    def create(cls, name: str, config: Config, root: Path | None = None, llm: LLM | None = None) -> "Project":
        directory = project_dir(name, root)
        if not config.namespace.endswith("#"):
            raise WorkflowError("l'espace de noms doit se terminer par « # »")
        if (directory / "state.json").exists():
            raise WorkflowError(f"le projet « {name} » existe déjà")
        (directory / "documents").mkdir(parents=True, exist_ok=True)
        (directory / "state.json").write_text(State(config=config).model_dump_json(indent=1), encoding="utf-8")
        p = cls(directory, llm)
        p._log("create", "system")
        return p

    @classmethod
    def open(cls, name: str, root: Path | None = None, llm: LLM | None = None) -> "Project":
        directory = project_dir(name, root)
        if not (directory / "state.json").exists():
            raise WorkflowError(f"aucun projet nommé « {name} »")
        return cls(directory, llm)

    @property
    def llm(self) -> LLM:
        if self._llm is None:
            self._llm = make_llm(self.dir)
        return self._llm

    @property
    def reference_dir(self) -> Path:
        own = self.dir / "reference"
        return own if own.exists() else REFERENCE

    @property
    def stale(self) -> bool:
        return self.state.trial is not None and self.state.trial_signature != signature(self.state)

    def _save(self) -> None:
        path = self.dir / "state.json"
        on_disk = json.loads(path.read_text(encoding="utf-8")).get("revision", 0)
        if on_disk != self.state.revision:
            raise WorkflowError("le projet a été modifié ailleurs : rechargez-le et réessayez")
        self.state.revision += 1
        tmp = path.with_suffix(".tmp")
        tmp.write_text(self.state.model_dump_json(indent=1), encoding="utf-8")
        tmp.replace(path)

    def _log(self, action: str, by: str, **details) -> None:
        entry = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "by": by, "action": action, **details}
        with (self.dir / "history.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def history(self) -> list[dict]:
        path = self.dir / "history.jsonl"
        return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []

    def _require(self, *stages: str) -> None:
        if self.state.stage not in stages:
            raise WorkflowError(f"impossible à l'étape « {STAGE_FR.get(self.state.stage, self.state.stage)} » (il faut : {' ou '.join(STAGE_FR.get(x, x) for x in stages)})")

    # -- inputs ------------------------------------------------------------
    def add_document(self, filename: str, data: bytes) -> None:
        self._require("setup")
        name = Path(filename).name
        if not name or name.startswith(".") or Path(name).suffix.lower() not in parsing.SUPPORTED:
            raise WorkflowError(f"document non pris en charge : « {filename} »")
        (self.dir / "documents" / name).write_bytes(data)
        self._log("add_document", "user", document=name)

    def remove_document(self, filename: str) -> None:
        self._require("setup")
        target = self.dir / "documents" / Path(filename).name
        if Path(filename).name != filename or not target.exists():
            raise WorkflowError(f"aucun document nommé « {filename} »")
        target.unlink()
        self.state.chunks = [c for c in self.state.chunks if c.doc != filename]
        self._save()
        self._log("remove_document", "user", document=filename)

    def set_questions(self, filename: str, text: str) -> int:
        self._require("setup")
        self.state.questions = parsing.parse_questions(filename, text)
        self._save()
        return len(self.state.questions)

    def documents(self) -> list[str]:
        return sorted(p.name for p in (self.dir / "documents").iterdir() if p.suffix.lower() in parsing.SUPPORTED)

    # -- step 1: vocabulary ------------------------------------------------
    def propose_vocabulary(self) -> None:
        self._require("setup", "vocabulary_review")
        s = self.state
        if not s.questions:
            raise WorkflowError("ajoutez d'abord les questions de compétence")
        if not s.chunks:
            docs = self.documents()
            if not docs:
                raise WorkflowError("ajoutez d'abord au moins un document")
            for d in docs:
                pages = parsing.parse_document(self.dir / "documents" / d, s.config.language)
                empty = [n for n, t in pages if not t.strip()]
                if empty:
                    self._log("empty_pages", "system", document=d, pages=empty)
                s.chunks += parsing.chunk_document(d, pages, provider().chunk_chars)
        manual = [t for t in s.terms if t.origin == "expert"]
        s.terms = vocabulary.propose(self.llm, s.chunks, s.questions, s.config.language) + manual
        s.stage = "vocabulary_review"
        self._save()
        self._log("propose_vocabulary", "llm", terms=len(s.terms))

    def update_terms(self, terms: list[Term], by: str) -> None:
        self._require("vocabulary_review")
        ids = [t.id for t in terms]
        if len(set(ids)) != len(ids):
            raise WorkflowError("deux termes ont le même identifiant")
        if any(not t.label.strip() for t in terms):
            raise WorkflowError("chaque terme doit avoir un libellé")
        before = {t.id: t for t in self.state.terms}
        changed = [t.label for t in terms if before.get(t.id) != t] + [f"-{before[i].label}" for i in before if i not in ids]
        if changed:
            self.state.terms = terms
            self._save()
            self._log("update_terms", by, terms=changed)

    def merge_terms(self, source_id: str, target_id: str, by: str) -> None:
        self._require("vocabulary_review")
        by_id = {t.id: t for t in self.state.terms}
        if source_id == target_id or not {source_id, target_id} <= set(by_id):
            raise WorkflowError("choisissez deux termes existants différents")
        src, dst = by_id[source_id], by_id[target_id]
        dst.synonyms = list(dict.fromkeys([*dst.synonyms, src.label, *src.synonyms]))
        dst.evidence += src.evidence
        dst.cq_ids = list(dict.fromkeys([*dst.cq_ids, *src.cq_ids]))
        self.state.terms.remove(src)
        self._save()
        self._log("merge_terms", by, source=src.label, target=dst.label)

    # -- step 2: main categories -------------------------------------------
    def propose_categories(self) -> None:
        self._require("categories", "categories_review")
        s = self.state
        s.categories = modeling.propose_categories(self.llm, s.terms, s.questions, s.config.title, s.config.language)
        s.stage = "categories_review"
        self._save()
        self._log("propose_categories", "llm", categories=[c.label for c in s.categories])

    def update_categories(self, categories: list[Category], by: str) -> None:
        self._require("categories_review")
        if any(not c.label.strip() for c in categories):
            raise WorkflowError("chaque catégorie doit avoir un nom")
        labels = [c.label.strip().lower() for c in categories]
        if len(set(labels)) != len(labels):
            raise WorkflowError("deux catégories ont le même nom")
        if categories != self.state.categories:
            self.state.categories = categories
            self._save()
            self._log("update_categories", by, categories=[c.label for c in categories if c.keep])

    # -- step 3: model -----------------------------------------------------
    def propose_model(self) -> list[EditResult]:
        self._require("modeling", "model_review")
        s = self.state
        lang = s.config.language
        model, log, s.unmodelled, s.model_notes = modeling.draft(self.llm, s.terms, s.questions, lang, s.model, s.chunks)
        model, more = modeling.refine_hierarchy(self.llm, model, lang)
        model, cq_log = modeling.cover(self.llm, model, lang)
        model, _, _ = review.translate(self.llm, model, lang, other_language(s.config))
        s.duplicates = review.find_duplicates(self.llm, model)
        s.model, s.stage = model, "model_review"
        self._save()
        log = log + more + cq_log
        self._log("propose_model", "llm", refused=[f"{r.edit.op} {r.edit.kind} {r.edit.label or r.edit.name}: {r.message}" for r in log if not r.applied])
        return log

    def apply(self, edits: list[Edit], by: str) -> list[EditResult]:
        self._require(*EDITABLE)
        if not by.strip() or by == "llm":
            raise WorkflowError("indiquez qui fait la modification")
        model, results = apply_edits(self.state.model, edits, by)
        self.state.model = model
        names = {e.name for _, e in model.elements()}
        self.state.links = [x for x in self.state.links if x.element in names]
        self._save()
        for r in results:
            self._log("edit", by, applied=r.applied, message=r.message, edit=r.edit.model_dump(exclude_none=True))
        return results

    def duplicates(self):
        return checks.duplicates(self.state.model, self.state.duplicates)

    def keep_apart(self, a: str, b: str, by: str) -> None:
        """The expert says these two are different concepts: stop proposing them as duplicates."""
        self._require(*EDITABLE)
        key = "|".join(sorted((a, b)))
        if key not in self.state.model.kept_apart:
            self.state.model.kept_apart.append(key)
            self._save()
            self._log("keep_apart", by, pair=key)

    def set_question_kind(self, cq_id: str, kind: CQKind, by: str) -> None:
        """What the answer is: decides whether retrieval must be able to list it."""
        self._require(*EDITABLE)
        hits = [q for q in [*self.state.model.cqs, *self.state.questions] if q.id == cq_id]
        if not hits or kind not in get_args(CQKind):
            raise WorkflowError(f"impossible de donner le type « {kind} » à la question « {cq_id} »")
        for q in hits:  # also on the original question, so a redraft keeps it
            q.kind, q.kind_set = kind, True
        self._save()
        self._log("set_question_kind", by, question=cq_id, kind=kind)

    def instruct(self, text: str) -> list[EditResult]:
        """Natural-language instruction -> proposed edits. Nothing is applied yet."""
        self._require(*EDITABLE)
        edits = modeling.instruct(self.llm, self.state.model, text, self.state.config.language)
        # dry run as an expert, so the preview shows what would really happen
        return apply_edits(self.state.model, edits, "preview")[1]

    def retry_gaps(self) -> list[EditResult]:
        self._require(*EDITABLE)
        model = self.state.model.model_copy(deep=True)
        self.state.model, log = modeling.cover(self.llm, model, self.state.config.language, only_gaps=True)
        self._save()
        self._log("retry_gaps", "llm", messages=[r.message for r in log])
        return log

    # -- step 4: standards and trial ----------------------------------------
    def propose_links(self) -> list[str]:
        self._require("trial", "final_review")
        s = self.state
        ref = reference.Reference.load(self.reference_dir, s.config.language)
        s.links = reference.propose(self.llm, s.model, ref, s.config.language, s.links) if ref.terms else []
        self._save()
        self._log("propose_links", "llm", links=len(s.links), problems=ref.problems)
        return ref.problems

    def decide_link(self, element: str, decision: str, by: str) -> None:
        self._require("final_review")
        if decision not in ("pending", "accepted", "refused"):
            raise WorkflowError("la décision doit être : en attente, acceptée ou refusée")
        link = next((x for x in self.state.links if x.element == element), None)
        if not link:
            raise WorkflowError(f"aucun lien proposé pour « {element} »")
        link.decision = decision
        self._save()
        self._log("decide_link", by, element=element, iri=link.iri, decision=decision)

    def run_trial(self) -> None:
        self._require("trial", "final_review")
        s = self.state
        s.trial = trial.run(self.llm, s.model, s.chunks)
        s.trial_signature = signature(s)
        s.stage = "final_review"
        self._save()
        self._log("run_trial", "llm", nodes=len(s.trial.nodes), edges=len(s.trial.edges))

    # -- step 5: last review before publishing -------------------------------
    def run_final_check(self) -> None:
        """Labels in both languages, then a last review for anything that slipped through."""
        self._require("checking", "publish_review")
        s, lang = self.state, self.state.config.language
        other = other_language(s.config)
        model, fixes, filled = review.translate(self.llm, s.model, lang, other, only_missing=True)
        s.model = model
        s.fixes = fixes + review.final_review(self.llm, model, s.trial, s.duplicates, lang, other)
        s.final_notes = [f"libellés en {LANG_FR.get(other, other)} ajoutés à {filled} élément(s)"] if filled else []
        s.stage = "publish_review"
        self._save()
        self._log("final_check", "llm", fixes=[f"{f.problem}: {f.edit.op} {f.edit.name or f.edit.label}" for f in s.fixes])

    # -- expert stops ------------------------------------------------------
    def approve(self, by: str, accepted: list[int] | None = None) -> list[Path]:
        """Approve the current review stop. Returns output files at the last one.
        At the publishing stop, `accepted` lists the final fixes to apply (default: those marked accepted)."""
        s = self.state
        self._require(*REVIEWS)
        if not by.strip() or by == "llm":
            raise WorkflowError("une validation nécessite le nom de la personne qui valide")
        stage = s.stage
        if stage == "publish_review":
            for i, f in enumerate(s.fixes):
                f.accepted = f.accepted if accepted is None else i in accepted
            s.model, done = review.apply_fixes(s.model, s.fixes, by)
            s.final_notes = [n for n in s.final_notes if not n.startswith(("applied", "not applied"))] + done
            s.stage = "published"
            s.approvals[stage] = f"{by} ({datetime.now(timezone.utc).date().isoformat()})"
            files = self._export()
            self._save()
            self._log("approve", by, stage=stage, fixes=done)
            return files
        if stage == "vocabulary_review":
            if not any(t.in_scope and t.kind == "class" for t in s.terms):
                raise WorkflowError("gardez au moins une classe")
            s.stage = "categories"
        elif stage == "categories_review":
            if not any(c.keep for c in s.categories):
                raise WorkflowError("gardez au moins une catégorie")
            s.model = modeling.category_classes(s.categories, s.model)
            s.stage = "modeling"
        else:
            problems = checks.errors(s.model)
            if problems:
                raise WorkflowError("à corriger d'abord : " + " ; ".join(f"{i.element} : {i.message}" for i in problems))
            if not s.model.classes:
                raise WorkflowError("le modèle est vide")
            if stage == "final_review" and self.stale:
                raise WorkflowError("le modèle a changé depuis l'essai : relancez l'essai")
            for _, e in s.model.elements():
                e.locked = True
            s.stage = "trial" if stage == "model_review" else "checking"
        s.approvals[stage] = f"{by} ({datetime.now(timezone.utc).date().isoformat()})"
        gaps = [c.cq_id for c in checks.coverage(s.model) if c.status == "gap"]
        files: list[Path] = []
        self._save()
        self._log("approve", by, stage=stage, open_questions=gaps if stage in ("model_review", "final_review") else [])
        return files

    def reopen(self, stage: str, by: str) -> None:
        """Go back to an earlier stop. Validated elements stay validated."""
        order = list(REVIEWS)
        all_stages = list(STAGES)
        if stage not in order or all_stages.index(stage) >= all_stages.index(self.state.stage):
            raise WorkflowError("on ne peut revenir qu'à une étape de validation antérieure")
        if stage == "final_review" and self.state.trial is None:
            raise WorkflowError("l'essai n'a pas encore été lancé")
        for later in order[order.index(stage):]:
            self.state.approvals.pop(later, None)
        self.state.stage = stage
        self._save()
        self._log("reopen", by, stage=stage)

    def _export(self) -> list[Path]:
        s = self.state
        out = self.dir / "output"
        out.mkdir(exist_ok=True)
        files = {
            f"{s.config.prefix}.owl": export.to_owl(s.model, s.links, s.config),
            "extraction_schema.json": json.dumps(export.extraction_schema(s.model), ensure_ascii=False, indent=2),
            "report.md": self.report(),
        }
        for name, text in files.items():
            (out / name).write_text(text, encoding="utf-8")
        return [out / n for n in files]

    def report(self) -> str:
        s, m = self.state, self.state.model
        answers = {a.cq_id: a for a in s.trial.answers} if s.trial else {}
        lines = [f"# {s.config.title}", "", f"{len(m.classes)} classes, {len(m.relations)} relations, {len(m.attributes)} attributs.", "",
                 "Validations : " + (" ; ".join(f"{STAGE_FR.get(k, k)} par {v}" for k, v in s.approvals.items()) or "aucune"), "",
                 "## Questions de compétence", "", "| Question | Modèle | Essai | Chemin |", "| --- | --- | --- | --- |"]
        status = {"covered": "couverte", "gap": "ouverte", "text_only": "texte", "answered": "réponse", "no_data": "sans données"}
        texts = {q.id: q.text for q in m.cqs}
        for c in checks.coverage(m):
            a = answers.get(c.cq_id)
            t = (f"{status[a.status]} ({a.rows} résultats)" if a and a.rows else
                 (f"{status[a.status]} : {a.reason}" if a else "pas lancé"))
            row = [f"{c.cq_id} : {texts[c.cq_id]}", status[c.status], t, c.path or c.reason]
            lines.append("| " + " | ".join(x.replace("|", "/").replace("\n", " ") for x in row) + " |")
        lines += ["", "« Réponse » signifie que le chemin renvoie des données dans l'essai, pas que la réponse est juste.", ""]
        sev = {"error": "erreur", "warning": "attention"}
        notes = export.notes(m, s.config) + [f"{sev[i.severity]} {i.element} : {i.message}" for i in checks.lint(m) if i.severity != "info"]
        if s.trial:
            notes += [f"non exprimable : {u.statement} ({u.reason})" for u in s.trial.unmapped] + [f"refusé à l'essai : {v}" for v in s.trial.violations]
        lines += ["## Catalogue", "", "| Sujet | Relation | Cible | Sens | Questions |", "| --- | --- | --- | --- | --- |"]
        lines += [f"| {e.subject} | {e.relation} | {e.target} | {e.direction} | {', '.join(e.cqs)} |" for e in export.catalog(m)[0]] + [""]
        if s.final_notes:
            lines += ["## Dernière vérification avant publication", "", *[f"- {n}" for n in s.final_notes], ""]
        lines += ["## Points ouverts", "", *([f"- {n}" for n in notes] or ["Aucun."]), "", "## Liens standard acceptés", ""]
        lines += [f"- {x.element} {'=' if x.relation == 'equivalent' else '⊑'} <{x.iri}>" for x in s.links if x.decision == "accepted"] or ["Aucun."]
        return "\n".join(lines) + "\n"


def project_dir(name: str, root: Path | None = None) -> Path:
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", name):
        raise WorkflowError("le nom court n'utilise que des minuscules, des chiffres, - et _")
    return (root or ROOT) / name


def create_demo(root: Path | None = None) -> Project:
    """The fictional media library, driven by canned answers (no API key, no cost)."""
    src = Path(__file__).resolve().parent.parent / "examples" / "mediatheque"
    directory = project_dir("demo-mediatheque", root)
    if directory.exists():
        shutil.rmtree(directory)
    p = Project.create("demo-mediatheque", Config(
        title="Médiathèque (démo)", namespace="http://example.org/ontology/mediatheque#", prefix="mediatheque"), root)
    (p.dir / "replay.txt").write_text(str(src / "replay"))
    shutil.copytree(src / "reference", p.dir / "reference")
    for f in sorted((src / "documents").iterdir()):
        p.add_document(f.name, f.read_bytes())
    p.set_questions("questions.txt", (src / "questions.txt").read_text(encoding="utf-8"))
    return p
