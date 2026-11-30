"""`ontogen demo|create|status|run|approve|reopen` — same operations as the UI, without it."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from . import checks  # noqa: E402  (settings are read from .env first)
from .llm import LLMError  # noqa: E402
from .parsing import SUPPORTED, ParseError, parse_questions  # noqa: E402
from .project import Project, WorkflowError, create_demo, list_projects  # noqa: E402
from .schema import Config, default_annotation_namespace  # noqa: E402


def advance(p: Project) -> None:
    """Run model work up to the next expert stop."""
    stage = p.state.stage
    if stage == "setup":
        p.propose_vocabulary()
    elif stage == "categories":
        p.propose_categories()
    elif stage == "modeling":
        p.propose_model()
    elif stage == "trial":
        p.propose_links()
        p.run_trial()
    elif stage == "checking":
        p.run_final_check()
    else:
        raise WorkflowError(f"stage '{stage}' waits for the expert: review it, then approve")


def status(p: Project) -> str:
    s, lines = p.state, [f"stage: {p.state.stage}"]
    if s.terms:
        lines.append(f"terms: {sum(t.in_scope for t in s.terms)} in scope / {len(s.terms)}")
    if s.categories:
        lines.append("categories: " + ", ".join(c.label for c in s.categories if c.keep))
    if s.model.classes:
        m = s.model
        lines.append(f"model: {len(m.classes)} classes, {len(m.relations)} relations, {len(m.attributes)} attributes")
        lines += [f"  {c.cq_id} {c.status}: {c.path or c.reason}" for c in checks.coverage(m)]
        lines += [f"  {i.severity} {i.element}: {i.message}" for i in checks.lint(m) if i.severity != "info"]
    if s.trial:
        lines.append(f"trial: {len(s.trial.nodes)} nodes, {len(s.trial.edges)} edges{' (out of date)' if p.stale else ''}")
        lines += [f"  {a.cq_id} {a.status} {a.rows or a.reason}" for a in s.trial.answers]
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(prog="ontogen")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo", help="create the fictional demo project (no API key)")
    sub.add_parser("list")
    c = sub.add_parser("create")
    c.add_argument("project")
    c.add_argument("--documents", type=Path, required=True, help="folder of .pdf/.docx/.txt/.md")
    c.add_argument("--questions", type=Path, required=True)
    c.add_argument("--title", required=True)
    c.add_argument("--namespace", required=True)
    c.add_argument("--prefix", required=True)
    c.add_argument("--language", default="fr")
    c.add_argument("--annotation-namespace", default=default_annotation_namespace())
    for name in ("status", "run", "approve", "reopen"):
        x = sub.add_parser(name)
        x.add_argument("project")
        if name in ("approve", "reopen"):
            x.add_argument("--by", required=True)
        if name == "reopen":
            x.add_argument("stage")
    a = ap.parse_args()
    try:
        if a.cmd == "demo":
            print(status(create_demo()))
        elif a.cmd == "list":
            print("\n".join(list_projects()))
        elif a.cmd == "create":
            # check every input first, so a typo does not leave a half-made project behind
            files = [f for f in sorted(a.documents.iterdir()) if f.is_file() and not f.name.startswith(".")]
            text = a.questions.read_text(encoding="utf-8-sig")
            parse_questions(a.questions.name, text)
            bad = [f.name for f in files if f.suffix.lower() not in SUPPORTED]
            if bad or not files:
                raise WorkflowError(f"unsupported documents: {', '.join(bad)}" if bad else f"no document in {a.documents}")
            p = Project.create(a.project, Config(title=a.title, namespace=a.namespace, prefix=a.prefix,
                               language=a.language, annotation_namespace=a.annotation_namespace))
            for f in files:
                p.add_document(f.name, f.read_bytes())
            p.set_questions(a.questions.name, text)
            print(status(p))
        else:
            p = Project.open(a.project)
            if a.cmd == "run":
                advance(p)
            elif a.cmd == "approve":
                for f in p.approve(a.by):
                    print(f"wrote {f}")
            elif a.cmd == "reopen":
                p.reopen(a.stage, a.by)
            print(status(p))
    except (WorkflowError, LLMError, ParseError, OSError) as err:
        sys.exit(f"error: {err}")


if __name__ == "__main__":
    main()
