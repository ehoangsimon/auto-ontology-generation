"""REST API: the contract for the production interface (Angular).

Long steps run as background jobs (`ontogen.tasks`: Cloud Tasks, its emulator, or a thread): start one
with POST /projects/{name}/jobs and follow it with GET /projects/{name}/job.
Authentication is left to the platform in front of it (the existing SSO); bind to localhost otherwise.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI, HTTPException, Request, UploadFile  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse  # noqa: E402

from . import export, runlog, tasks  # noqa: E402
from .naming import slugify  # noqa: E402
from pydantic import BaseModel  # noqa: E402

from . import checks  # noqa: E402
from .cli import advance  # noqa: E402
from .llm import LLMError  # noqa: E402
from .parsing import ParseError  # noqa: E402
from .project import ROOT, Project, WorkflowError, create_demo, list_projects  # noqa: E402
from .schema import (Category, CQKind, Config, Coverage, Duplicate, Edit, EditResult, Issue, State, Term,  # noqa: E402
                     default_annotation_namespace)

app = FastAPI(title="Ontology generation", version="0.1")


@app.exception_handler(WorkflowError)
@app.exception_handler(ParseError)
def _conflict(_: Request, err: Exception) -> JSONResponse:
    return JSONResponse({"detail": str(err)}, status_code=409)


@app.exception_handler(LLMError)
def _upstream(_: Request, err: Exception) -> JSONResponse:
    return JSONResponse({"detail": str(err)}, status_code=502)


@app.exception_handler(RuntimeError)
def _busy(_: Request, err: Exception) -> JSONResponse:
    return JSONResponse({"detail": str(err)}, status_code=409)


class By(BaseModel):
    by: str


class Create(BaseModel):
    title: str
    language: str = "fr"
    second_language: str = ""
    name: str = ""  # derived from the title when empty
    namespace: str = ""  # derived from the name when empty
    annotation_namespace: str = ""


class Summary(BaseModel):
    name: str
    title: str
    stage: str
    updated: str
    job: tasks.Job | None


class QuestionsText(BaseModel):
    text: str


class Merge(By):
    source: str
    target: str


class Pair(By):
    a: str
    b: str


class Approval(By):
    accepted: list[int] | None = None  # final check: the corrections to apply (default: all ticked)


class StartJob(BaseModel):
    step: Literal["vocabulary", "categories", "model", "links", "trial", "gaps", "final_check"]


class Work(BaseModel):
    project: str
    step: str
    job: str


class JobView(BaseModel):
    job: tasks.Job | None
    log: list[str]


class Reopen(By):
    stage: str


class Edits(By):
    edits: list[Edit]


class Terms(By):
    terms: list[Term]


class Categories(By):
    categories: list[Category]


class Decision(By):
    decision: Literal["pending", "accepted", "refused"]


class Kind(By):
    kind: CQKind


class Instruction(BaseModel):
    text: str


class CatalogRow(BaseModel):
    subject: str
    relation: str
    target: str
    direction: str
    cqs: list[str]


class View(BaseModel):
    name: str
    state: State
    coverage: list[Coverage]
    issues: list[Issue]
    duplicates: list[Duplicate]
    notes: list[str]  # how the model will be published: catalogue limits, withheld synonyms
    catalog: list[CatalogRow]
    stale: bool
    documents: list[str]
    job: tasks.Job | None


def _view(p: Project) -> View:
    m = p.state.model
    return View(name=p.dir.name, state=p.state, coverage=checks.coverage(m), issues=checks.lint(m), duplicates=p.duplicates(),
                notes=export.notes(m, p.state.config),
                catalog=[CatalogRow(subject=e.subject, relation=e.relation, target=e.target, direction=e.direction, cqs=list(e.cqs))
                         for e in export.catalog(m)[0]],
                stale=p.stale, documents=p.documents(), job=tasks.read(p.dir))


@app.get("/projects")
def projects() -> list[Summary]:
    out = []
    for n in list_projects():
        p = Project.open(n)
        when = datetime.fromtimestamp((p.dir / "state.json").stat().st_mtime, timezone.utc).isoformat(timespec="seconds")
        out.append(Summary(name=n, title=p.state.config.title, stage=p.state.stage, updated=when, job=tasks.read(p.dir)))
    return sorted(out, key=lambda x: x.updated, reverse=True)


@app.post("/projects", status_code=201)
def create(body: Create) -> View:
    name = slugify(body.name or body.title)
    if not name or not body.title.strip():
        raise WorkflowError("donnez un nom au domaine")
    return _view(Project.create(name, Config(
        title=body.title.strip(), language=body.language, second_language=body.second_language, prefix=name,
        namespace=body.namespace.strip() or f"http://example.org/ontology/{name}#",
        annotation_namespace=body.annotation_namespace.strip() or default_annotation_namespace())))


@app.post("/demo", status_code=201)
def demo() -> View:
    return _view(create_demo())


@app.get("/projects/{name}")
def read(name: str) -> View:
    return _view(Project.open(name))


@app.post("/projects/{name}/documents")
async def documents(name: str, file: UploadFile) -> View:
    p = Project.open(name)
    p.add_document(file.filename or "", await file.read())
    return _view(p)


@app.post("/projects/{name}/questions")
async def questions(name: str, file: UploadFile) -> View:
    p = Project.open(name)
    try:
        text = (await file.read()).decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(422, "the question file must be UTF-8 text")
    p.set_questions(file.filename or "", text)
    return _view(p)


@app.delete("/projects/{name}/documents/{filename}")
def remove_document(name: str, filename: str) -> View:
    p = Project.open(name)
    p.remove_document(filename)
    return _view(p)


@app.put("/projects/{name}/questions")
def questions_text(name: str, body: QuestionsText) -> View:
    p = Project.open(name)
    p.set_questions("questions.txt", body.text)
    return _view(p)


@app.post("/projects/{name}/run")
def run(name: str) -> View:
    """Model work up to the next expert stop, inside the request (tests, scripts). The page uses /jobs."""
    p = Project.open(name)
    advance(p)
    return _view(p)


JOB_STEPS = {
    "vocabulary": ("Lecture des documents", lambda p: p.propose_vocabulary()),
    "categories": ("Proposition des catégories principales", lambda p: p.propose_categories()),
    "model": ("Rédaction du modèle", lambda p: p.propose_model()),
    "links": ("Recherche de termes standard", lambda p: p.propose_links()),
    "trial": ("Essai sur vos documents", lambda p: (p.propose_links(), p.run_trial()) if p.state.stage == "trial" else p.run_trial()),
    "gaps": ("Questions ouvertes", lambda p: p.retry_gaps()),
    "final_check": ("Dernière vérification avant publication", lambda p: p.run_final_check()),
}


@app.post("/projects/{name}/jobs", status_code=202)
def start_job(name: str, body: StartJob) -> tasks.Job:
    p = Project.open(name)
    label, fn = JOB_STEPS[body.step]
    return tasks.enqueue(name, p.dir, body.step, label, lambda: fn(Project.open(name)))


@app.get("/projects/{name}/job")
def job(name: str, lines: int = 40) -> JobView:
    p = Project.open(name)
    return JobView(job=tasks.read(p.dir), log=runlog.tail(p.dir, lines))


@app.post("/tasks/run")
def worker(body: Work) -> tasks.Job:
    """Called by Cloud Tasks. Restrict it to the queue's service account in production (Cloud Run IAM)."""
    p = Project.open(body.project)
    _, fn = JOB_STEPS[body.step]
    try:
        return tasks.execute(p.dir, body.job, lambda: fn(Project.open(body.project)))
    except LookupError:
        raise HTTPException(404, "tâche inconnue")


@app.post("/projects/{name}/terms/merge")
def merge_terms(name: str, body: Merge) -> View:
    p = Project.open(name)
    p.merge_terms(body.source, body.target, body.by)
    return _view(p)


@app.post("/projects/{name}/keep-apart")
def keep_apart(name: str, body: Pair) -> View:
    p = Project.open(name)
    p.keep_apart(body.a, body.b, body.by)
    return _view(p)


@app.put("/projects/{name}/terms")
def terms(name: str, body: Terms) -> View:
    p = Project.open(name)
    p.update_terms(body.terms, body.by)
    return _view(p)


@app.get("/help")
def help_texts() -> dict:
    """What each step is for and what each decision changes, plus a glossary, for the domain expert."""
    from . import help
    return {"glossary": help.GLOSSARY, "pages": help.PAGES}


@app.put("/projects/{name}/categories")
def categories(name: str, body: Categories) -> View:
    p = Project.open(name)
    p.update_categories(body.categories, body.by)
    return _view(p)


@app.post("/projects/{name}/edits")
def edits(name: str, body: Edits) -> list[EditResult]:
    return Project.open(name).apply(body.edits, body.by)


@app.post("/projects/{name}/questions/{cq_id}/kind")
def question_kind(name: str, cq_id: str, body: Kind) -> View:
    p = Project.open(name)
    p.set_question_kind(cq_id, body.kind, body.by)
    return _view(p)


@app.post("/projects/{name}/instruct")
def instruct(name: str, body: Instruction) -> list[EditResult]:
    """Preview only: send the edits you keep to /edits."""
    return Project.open(name).instruct(body.text)


@app.post("/projects/{name}/retry-gaps")
def retry(name: str) -> View:
    p = Project.open(name)
    p.retry_gaps()
    return _view(p)


@app.post("/projects/{name}/trial")
def rerun_trial(name: str) -> View:
    p = Project.open(name)
    p.run_trial()
    return _view(p)


@app.post("/projects/{name}/links/{element}")
def link(name: str, element: str, body: Decision) -> View:
    p = Project.open(name)
    p.decide_link(element, body.decision, body.by)
    return _view(p)


@app.post("/projects/{name}/approve")
def approve(name: str, body: Approval) -> View:
    p = Project.open(name)
    p.approve(body.by, body.accepted)
    return _view(p)


@app.post("/projects/{name}/reopen")
def reopen(name: str, body: Reopen) -> View:
    p = Project.open(name)
    p.reopen(body.stage, body.by)
    return _view(p)


@app.get("/projects/{name}/history")
def history(name: str) -> list[dict]:
    return Project.open(name).history()


@app.get("/projects/{name}/owl")
def owl(name: str) -> FileResponse:
    p = Project.open(name)
    return output(name, f"{p.state.config.prefix}.owl")


MEDIA = {".owl": "application/rdf+xml", ".json": "application/json", ".md": "text/markdown; charset=utf-8"}


@app.get("/projects/{name}/files/{filename}")
def output(name: str, filename: str) -> FileResponse:
    p = Project.open(name)
    path = p.dir / "output" / filename
    allowed = {f"{p.state.config.prefix}.owl", "extraction_schema.json", "report.md"}
    if p.state.stage != "published" or filename not in allowed or not path.exists():
        raise WorkflowError("l'ontologie n'est pas encore publiée")
    return FileResponse(path, media_type=MEDIA[path.suffix], filename=path.name)


@app.get("/projects/{name}/files")
def outputs(name: str) -> list[str]:
    p = Project.open(name)
    out = p.dir / "output"
    return sorted(f.name for f in out.iterdir()) if p.state.stage == "published" and out.exists() else []
