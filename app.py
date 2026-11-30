"""Streamlit review interface (stand-in for the production Angular page).

Run: streamlit run app.py
"""
import html
import re
import time

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

load_dotenv()

from ontogen import checks, export, help, jobs, runlog  # noqa: E402
from ontogen.llm import LLMError  # noqa: E402
from ontogen.parsing import ParseError  # noqa: E402
from ontogen.naming import slugify  # noqa: E402
from ontogen.project import REVIEWS, ROOT, Project, WorkflowError, create_demo, list_projects  # noqa: E402
from ontogen.schema import STAGES, Category, Config, Term, default_annotation_namespace, edit, other_language  # noqa: E402

st.set_page_config(page_title="Ontology workshop", layout="wide")
ERRORS = (WorkflowError, LLMError, ParseError, ValueError, OSError)
STEPS = [("setup", "Inputs"), ("vocabulary_review", "1 · Vocabulary"), ("categories_review", "2 · Main categories"),
         ("model_review", "3 · Model"), ("final_review", "4 · Trial & standards"), ("publish_review", "5 · Final check"),
         ("published", "Published")]
# what runs after each approval, so that the expert only ever reviews and approves
NEXT = {"vocabulary_review": ("propose_categories", "Proposing the main categories…", "Main categories proposed: check them below"),
        "categories_review": ("propose_model", "Drafting the model…", "Model drafted"),
        "model_review": ("trial", "Trial ingestion…", "Trial done"),
        "final_review": ("run_final_check", "Last review before publishing…", "Last review done: check the corrections below")}
PROBLEM = {"duplicate": "Duplicate", "specific_name": "Named after one particular thing", "document_section": "Document section",
           "period_value": "Value that changes every period", "wrong_language": "Wrong language", "empty": "Unused",
           "wrong_link": "Wrong link", "other": "Other"}
DATATYPES = ["string", "integer", "decimal", "boolean", "date", "dateTime"]
KIND = {"enumerate": "a list of things", "lookup": "a value or one thing", "aggregate": "a count or calculation", "text_only": "an explanation, from the text"}
ICON = {"covered": "✅", "answered": "✅", "gap": "❌", "no_data": "⚠️", "text_only": "📄",
        "error": "❌", "warning": "⚠️", "info": "·"}


@st.cache_resource
def registry() -> dict:
    """Running steps, shared by every page of this app and kept across refreshes."""
    return {}


def report(out, ok: str) -> None:
    """Keep the outcome of an action for the next page run."""
    results = out if isinstance(out, list) and out and hasattr(out[0], "applied") else []
    bad = [r for r in results if not r.applied]
    st.session_state["flash"] = [("success", ok)] if not bad or len(bad) < len(results) else []
    st.session_state["flash"] += [("warning", f"Not applied — {r.edit.label or r.edit.name}: {r.message}") for r in bad]


def act(fn, *args, ok: str = "Done", spinner: str | None = None, **kw):
    """Run an action; show its outcome after the rerun."""
    try:
        if spinner:  # long step: run it in the background, the page follows its log
            jobs.start(registry(), str(p.dir.resolve()), spinner, ok, lambda: fn(*args, **kw), runlog.project_logger(p.dir))
            out = None
        else:
            out = fn(*args, **kw)
    except (*ERRORS, RuntimeError) as err:
        st.error(str(err))
        return None
    if not spinner:
        report(out, ok)
    st.rerun()


def follow(job) -> None:
    """Show a running step until it ends, then its outcome."""
    title, lines = st.empty(), st.empty()
    while job.running:
        title.info(f"{job.label}  {job.elapsed}. You can refresh or close this page: the step goes on as long as the app runs.")
        lines.code("\n".join(runlog.tail(p.dir, 25)) or "starting…", language=None)
        time.sleep(0.5)
    registry().pop(str(p.dir.resolve()), None)
    if job.error:
        st.session_state["flash"] = [("error", str(job.error))]
    else:
        report(job.result, job.ok)
    st.rerun()


def flash():
    for kind, msg in st.session_state.pop("flash", []):
        getattr(st, kind)(msg)


def split(v) -> list[str]:
    return [x.strip() for x in str(v if pd.notna(v) else "").split(";") if x.strip()]


def text(v) -> str:
    return "" if v is None or (not isinstance(v, list) and pd.isna(v)) else str(v).strip()


# -- sidebar ------------------------------------------------------------------
with st.sidebar:
    st.title("Ontology workshop")
    names = list_projects()
    if st.session_state.get("open") in names:
        st.session_state["project"] = st.session_state.pop("open")
    chosen = st.selectbox("Project", names, key="project", index=0 if names else None, placeholder="No project yet")
    # kept on disk so that a page refresh does not lock the buttons again
    who = ROOT / ".reviewer"
    if "me" not in st.session_state and who.exists():
        st.session_state["me"] = who.read_text(encoding="utf-8").strip()
    me = st.text_input("Your name", key="me", help="Recorded with every decision")
    if me.strip() and (not who.exists() or who.read_text(encoding="utf-8").strip() != me.strip()):
        ROOT.mkdir(parents=True, exist_ok=True)
        who.write_text(me.strip(), encoding="utf-8")
    if st.button("Load the demo", help="Fictional media library with canned answers: no API key, no cost. Resets the demo."):
        create_demo()
        st.session_state["open"] = "demo-mediatheque"
        st.rerun()
    with st.expander("New project", expanded=not names):
        with st.form("new", border=False):
            title = st.text_input("Title", key="new_title", placeholder="e.g. Santé collective")
            lang = st.selectbox("Language of labels", ["fr", "en"])
            st.caption("The rest is optional: left empty, it is derived from the title.")
            slug = st.text_input("Short name", key="new_slug", help="Used for the folder and the OWL file name")
            ns = st.text_input("Namespace", key="new_ns", help="Ends with #. Default: http://example.org/ontology/<short name>#")
            ann = st.text_input("Annotation namespace", default_annotation_namespace())
            if st.form_submit_button("Create"):
                try:
                    name = slugify(slug or title)
                    if not name:
                        raise WorkflowError("give the project a title")
                    Project.create(name, Config(title=title.strip() or name, namespace=ns.strip() or f"http://example.org/ontology/{name}#",
                                                prefix=name, language=lang, annotation_namespace=ann.strip()))
                    st.session_state["open"] = name
                    st.rerun()
                except ERRORS as err:
                    st.error(str(err))

if not chosen:
    st.info("Create a project in the sidebar, or load the demo.")
    st.stop()

p = Project.open(chosen)
s, m = p.state, p.state.model
stage = s.stage
shown = {"categories": "vocabulary_review", "modeling": "categories_review", "trial": "model_review",
         "checking": "final_review"}.get(stage, stage)
position = [k for k, _ in STEPS].index(shown)
st.subheader(s.config.title)
st.markdown(" → ".join(f"**:blue[{n}]**" if i == position else (f"~~{n}~~" if i < position else n) for i, (_, n) in enumerate(STEPS)))
if (p.dir / "replay.txt").exists():
    st.caption("Demo project: every model answer is canned.")
if help.page(shown):
    with st.expander(f"How this step works: {help.PAGES[shown]['title']}"):
        st.markdown(help.page(shown))
        st.caption("Words like class, attribute or relation are explained in the Glossary, in the sidebar.")
flash()


if running := registry().get(str(p.dir.resolve())):
    follow(running)


def approve_bar(label: str, note: str = ""):
    st.divider()
    c1, c2 = st.columns([3, 1])
    c1.caption(note or "Your approval freezes this step. You can come back to it later.")
    if c2.button(label, type="primary", disabled=not me.strip(), width="stretch"):
        step = NEXT.get(s.stage)
        if not step:
            act(p.approve, me, ok="Approved")
        else:  # approve, then start the next step straight away
            try:
                p.approve(me)
            except ERRORS as err:
                st.error(str(err))
                return
            fn, spinner, ok = step
            act(run_trial if fn == "trial" else getattr(p, fn), spinner=spinner, ok=ok)
    if not me.strip():
        c2.caption("Enter your name in the sidebar first.")


def quotes(e):
    for v in e.evidence:
        mark = "" if v.verified else "  \n:red[not found in the document as written]"
        st.markdown(f"> {html.escape(v.quote)}\n\n:gray[{v.doc}, p. {v.page}]{mark}")
    if not e.evidence:
        st.caption("No quote from the documents.")


# -- inputs -------------------------------------------------------------------
def inputs():
    left, right = st.columns(2)
    with left:
        st.markdown("**Documents**")
        files = st.file_uploader("PDF, DOCX, TXT or MD", type=["pdf", "docx", "txt", "md"], accept_multiple_files=True)
        if files and st.button("Add documents"):
            act(lambda: [p.add_document(f.name, f.getvalue()) for f in files] and None, ok="Documents added")
        for d in p.documents():
            st.write("·", d)
    with right:
        st.markdown("**Competency questions**")
        raw = st.text_area("One per line", "\n".join(q.text for q in s.questions), height=220)
        up = st.file_uploader("or a file", type=["txt", "md", "csv"])
        if st.button("Save questions"):
            name, body = (up.name, up.getvalue().decode("utf-8-sig")) if up else ("questions.txt", raw)
            act(p.set_questions, name, body, ok="Questions saved")
        st.caption(f"{len(s.questions)} saved")
    st.divider()
    if st.button("Propose the vocabulary", type="primary", disabled=not (p.documents() and s.questions)):
        act(p.propose_vocabulary, spinner="Reading the documents…", ok="Vocabulary proposed: review it below")


# -- stop 1 -------------------------------------------------------------------
def vocabulary():
    st.markdown("Is this the language of your domain? Untick what does not belong, fix wording, add what is missing.")
    q_text = {q.id: q.text for q in s.questions}
    kept = [t for t in s.terms if t.in_scope]
    view = st.segmented_control("Show", ["Kept", "Set aside", "All"], default="All" if len(s.terms) <= 60 else "Kept", key="term_view",
                                help="Set aside = proposed as out of scope. Tick Keep to bring one back.")
    visible = {"Kept": kept, "Set aside": [t for t in s.terms if not t.in_scope]}.get(view, s.terms)
    st.caption(f"{len(kept)} kept, {len(s.terms) - len(kept)} set aside. Save before changing the view.")
    rows = [{"id": t.id, "Keep": t.in_scope, "Term": t.label, "Kind": t.kind, "Definition": t.definition,
             "Synonyms": "; ".join(t.synonyms), "Questions": ", ".join(t.cq_ids),
             "Source": ("question only" if t.origin == "cq" else "expert" if t.origin == "expert" else
                        f"{sum(v.verified for v in t.evidence)} quote(s)" if any(v.verified for v in t.evidence) else "⚠ unverified"),
             "Why": t.note} for t in visible]
    df = pd.DataFrame(rows, columns=["id", "Keep", "Term", "Kind", "Definition", "Synonyms", "Questions", "Source", "Why"])  # ids live in a hidden column: a visible index would be editable
    edited = st.data_editor(
        df, key=f"terms-{s.revision}-{view}", num_rows="dynamic", width="stretch", hide_index=True, height=520,
        disabled=["Questions", "Source", "Why"],
        column_config={"id": None, "Kind": st.column_config.SelectboxColumn(options=["class", "relation", "attribute", "instance"], required=True),
                       "Keep": st.column_config.CheckboxColumn(default=True, width="small"),
                       "Term": st.column_config.TextColumn(required=True),
                       "Synonyms": st.column_config.TextColumn(help="separated by ;"),
                       "Definition": st.column_config.TextColumn(width="large")})
    old = {t.id: t for t in s.terms}
    new = []
    for _, r in edited.iterrows():
        key = text(r["id"])
        if not key and not text(r["Term"]):
            continue
        t = old[key].model_copy(deep=True) if key in old else Term(id=f"X{len(new) + 1}_{s.revision}", label="", kind="class", origin="expert")
        t.label, t.kind, t.definition = text(r["Term"]), text(r["Kind"]) or "class", text(r["Definition"])
        t.synonyms, t.in_scope = split(r["Synonyms"]), bool(r["Keep"]) if pd.notna(r["Keep"]) else True
        new.append(t)
    # terms of the other view stay as they are, in their place
    shown_ids, edited_by_id = {t.id for t in visible}, {t.id: t for t in new}
    new = [edited_by_id.pop(t.id, None) if t.id in shown_ids else t for t in s.terms]
    new = [t for t in new if t] + list(edited_by_id.values())
    dirty = [t for t in new] != s.terms
    if st.button("Save changes", disabled=not (dirty and me.strip()), help="Needs your name"):
        act(p.update_terms, new, me, ok="Saved")
    a, b = st.columns(2)
    with a, st.expander("Source quotes"):
        t = st.selectbox("Term", s.terms, format_func=lambda t: t.label, key="quote_term")
        if t:
            quotes(t)
            for c in t.cq_ids:
                st.caption(f"{c}: {q_text[c]}")
    with b, st.expander("Merge two terms"):
        src = st.selectbox("This term…", s.terms, format_func=lambda t: t.label, key="m_src")
        dst = st.selectbox("…is the same as", s.terms, format_func=lambda t: t.label, key="m_dst", index=min(1, len(s.terms) - 1))
        if st.button("Merge", disabled=not me.strip() or dirty):
            act(p.merge_terms, src.id, dst.id, me, ok=f"'{src.label}' is now a synonym of '{dst.label}'")
    asked = {c for t in s.terms if t.in_scope for c in t.cq_ids}
    missing = [q for q in s.questions if q.id not in asked]
    if missing:
        st.warning("No kept term is tied to: " + " · ".join(f"{q.id} {q.text}" for q in missing))
    if dirty:
        st.info("Save your changes before approving.")
    else:
        approve_bar("Approve vocabulary", f"{sum(t.in_scope for t in s.terms)} of {len(s.terms)} terms kept.")


def run_trial():
    p.propose_links()
    p.run_trial()


# -- stop 2 -------------------------------------------------------------------
def categories_page():
    if not s.categories:  # a project started before this step existed
        st.info("No main categories yet: they are proposed from your approved vocabulary.")
        if st.button("Propose the main categories", type="primary"):
            act(p.propose_categories, spinner="Proposing the main categories…", ok="Main categories proposed: check them below")
        return
    st.markdown("The main kinds of things in your domain. Every detailed class will be placed under one of them. "
                "Untick what does not belong, reword what is unclear, add what is missing, then approve.")
    rows = [{"i": i, "Keep": c.keep, "Category": c.label, "Also called": "; ".join(c.synonyms), "What it is": c.definition,
             "Covers": ", ".join(c.examples)} for i, c in enumerate(s.categories)]
    df = pd.DataFrame(rows, columns=["i", "Keep", "Category", "Also called", "What it is", "Covers"])
    edited = st.data_editor(df, key=f"cats-{s.revision}", num_rows="dynamic", hide_index=True, width="stretch",
                            disabled=["Covers"], column_config={
                                "i": None, "Keep": st.column_config.CheckboxColumn(default=True, width="small"),
                                "Category": st.column_config.TextColumn(required=True, help="One concept: put other wordings in Also called"),
                                "Also called": st.column_config.TextColumn(help="separated by ;"),
                                "What it is": st.column_config.TextColumn(width="large"),
                                "Covers": st.column_config.TextColumn("Covers (from your vocabulary)", width="large")})
    new = []
    for _, r in edited.iterrows():
        if not text(r["Category"]):
            continue
        old = s.categories[int(r["i"])] if pd.notna(r["i"]) else Category(label="")
        new.append(old.model_copy(update={"label": text(r["Category"]), "definition": text(r["What it is"]), "synonyms": split(r["Also called"]),
                                          "keep": bool(r["Keep"]) if pd.notna(r["Keep"]) else True}))
    dirty = new != s.categories
    if dirty:
        st.caption("Unsaved changes" + ("" if me.strip() else ": enter your name in the sidebar to save them"))
    if st.button("Save changes", key="save-cats", disabled=not (dirty and me.strip())):
        act(p.update_categories, new, me, ok="Saved")
    if dirty:
        st.info("Save your changes before approving.")
    else:
        approve_bar("Approve the categories", f"{sum(c.keep for c in s.categories)} categories kept. The detailed model is drafted next.")
    with st.expander("Propose again"):
        st.caption("A new proposal from the vocabulary replaces this list.")
        if st.button("Propose the categories again"):
            act(p.propose_categories, spinner="Proposing the main categories…", ok="New proposal ready")


# -- stop 3 -------------------------------------------------------------------
def dot(only: set[str] | None) -> str:
    def esc(x):
        return x.replace("\\", "\\\\").replace('"', '\\"')

    keep = {c.name for c in m.classes if only is None or c.name in only}
    out = ['digraph { rankdir=LR; node [shape=box, style="rounded,filled", fillcolor="#eef3fb", color="#7a93b8", fontname=Helvetica, fontsize=11]; edge [fontname=Helvetica, fontsize=9, color="#555555"];']
    for c in m.classes:
        if c.name in keep:
            attrs = "".join(f"\\n· {esc(a.label)}" for a in m.attributes if a.domain == c.name)
            out.append(f'"{c.name}" [label="{esc(c.label)}{attrs}"];')
            if c.parent in keep:
                out.append(f'"{c.name}" -> "{c.parent}" [arrowhead=empty, style=dashed, label="est un"];')
    out += [f'"{r.domain}" -> "{r.range}" [label="{esc(r.label)}"];' for r in m.relations if {r.domain, r.range} <= keep]
    return "\n".join(out + ["}"])


def table(kind: str, rows: list[dict], columns: dict, fields: dict):
    """Editable table -> typed edits."""
    df = pd.DataFrame(rows, columns=["name", *columns, "Status"])
    before = {r["name"]: r for _, r in df.iterrows()}
    edited = st.data_editor(df, key=f"{kind}-{s.revision}", num_rows="dynamic", hide_index=True, width="stretch",
                            disabled=["Status"], column_config={"name": None, **columns})
    edits, kept = [], set()
    for _, r in edited.iterrows():
        key = text(r["name"])
        values = {f: fn(r[c]) for c, (f, fn) in fields.items()}
        if key in before:
            kept.add(key)
            changed = {f: v for c, (f, fn) in fields.items() if (v := values[f]) != fn(before[key][c])}
            if changed:
                edits.append(edit("update", kind, name=key, **changed))
        elif values["label"]:
            edits.append(edit("add", kind, **values))
    edits += [edit("remove", kind, name=k, rationale="removed by the expert") for k in before if k not in kept]
    if edits:
        st.caption(f"{len(edits)} unsaved change(s)" + ("" if me.strip() else ": enter your name in the sidebar to save them"))
    else:
        st.caption("A cell counts as changed once you leave it (Enter, Tab or a click elsewhere).")
    if st.button("Save changes", key=f"save-{kind}", disabled=not (edits and me.strip())):
        act(p.apply, edits, me, ok="Saved")
    return bool(edits)


def status_of(e, used):
    return " ".join(x for x in ["🔒" if e.locked else "", ",".join(used.get(e.name, [])),
                                "" if e.origin != "cq" else "(added for a question)"] if x)


def editor() -> bool:
    used, names = checks.used_by_cqs(m), [c.name for c in m.classes]
    second = f"Label ({other_language(s.config)})"
    Tr = st.column_config.TextColumn(help="The label in the second language, written to the OWL file with its language tag")
    Text, Select = st.column_config.TextColumn, st.column_config.SelectboxColumn
    dirty = False
    t1, t2, t3, t4, t5 = st.tabs([f"Classes ({len(m.classes)})", f"Relations ({len(m.relations)})",
                                  f"Attributes ({len(m.attributes)})", "Merge / sources", "Ask for a change"])
    with t1:
        dirty |= table("class", [{"name": c.name, "Label": c.label, second: c.translation, "Is a kind of": c.parent, "Definition": c.definition,
                                  "Synonyms": "; ".join(c.synonyms), "Status": status_of(c, used)} for c in m.classes],
                       {"Label": Text(required=True), second: Tr, "Is a kind of": Select(options=names), "Definition": Text(width="large"), "Synonyms": Text(help="separated by ;")},
                       {"Label": ("label", text), second: ("translation", text), "Is a kind of": ("parent", text), "Definition": ("definition", text), "Synonyms": ("synonyms", split)})
    with t2:
        dirty |= table("relation", [{"name": r.name, "From": r.domain, "Label": r.label, second: r.translation, "To": r.range, "Definition": r.definition,
                                     "Status": status_of(r, used)} for r in m.relations],
                       {"From": Select(options=names, required=True), "Label": Text(required=True), second: Tr, "To": Select(options=names, required=True), "Definition": Text(width="large")},
                       {"From": ("domain", text), "Label": ("label", text), second: ("translation", text), "To": ("range", text), "Definition": ("definition", text)})
    with t3:
        dirty |= table("attribute", [{"name": a.name, "Class": a.domain, "Label": a.label, second: a.translation, "Type": a.datatype, "Allowed values": "; ".join(a.allowed_values),
                                      "Definition": a.definition, "Status": status_of(a, used)} for a in m.attributes],
                       {"Class": Select(options=names, required=True), "Label": Text(required=True), second: Tr, "Type": Select(options=DATATYPES, required=True, default="string"),
                        "Allowed values": Text(help="separated by ;"), "Definition": Text(width="large")},
                       {"Class": ("domain", text), "Label": ("label", text), second: ("translation", text), "Type": ("datatype", lambda v: text(v) or "string"),
                        "Allowed values": ("allowed_values", split), "Definition": ("definition", text)})
    with t4:
        a, b = st.columns(2)
        els = m.elements()
        with a:
            kind = st.radio("Merge two", ["class", "relation", "attribute"], horizontal=True)
            pool = [e for k, e in els if k == kind]
            if len(pool) > 1:
                src = st.selectbox("This one…", pool, format_func=lambda e: f"{e.label} ({e.name})")
                dst = st.selectbox("…becomes part of", pool, index=1, format_func=lambda e: f"{e.label} ({e.name})")
                if st.button("Merge", key="merge-el", disabled=not me.strip()):
                    act(p.apply, [edit("merge", kind, name=src.name, merge_into=dst.name)], me, ok="Merged")
        with b:
            e = st.selectbox("Sources of", [e for _, e in els], format_func=lambda e: e.label) if els else None
            if e:
                quotes(e)
    with t5:
        ask = st.text_area("Describe the change in your own words", placeholder="Une formule a un nombre maximal d'emprunts.")
        if st.button("Preview", disabled=not ask.strip()):
            try:
                with st.spinner("Translating…"):
                    st.session_state["preview"] = (chosen, s.revision, p.instruct(ask))
            except ERRORS as err:
                st.error(str(err))
        owner, rev, preview = st.session_state.get("preview", (None, None, []))
        if owner == chosen and rev == s.revision:
            if not preview:
                st.info("No change could be derived from that. Try to be more specific.")
            keep = [r.edit for i, r in enumerate(preview)
                    if st.checkbox(f"{r.message if r.applied else 'Not possible: ' + r.message}", value=r.applied, disabled=not r.applied, key=f"pv-{rev}-{i}",
                                   help=r.edit.definition or r.edit.rationale or None)]
            if preview and st.button("Apply the ticked changes", disabled=not (keep and me.strip())):
                act(p.apply, keep, me, ok="Applied")
    return dirty


def questions_panel():
    answers = {a.cq_id: a for a in s.trial.answers} if s.trial and not p.stale else {}
    cov = checks.coverage(m)
    texts = {q.id: q.text for q in m.cqs}
    gaps = [c for c in cov if c.status == "gap"]
    for c in cov:
        a = answers.get(c.cq_id)
        icon = ICON[a.status if a else c.status]
        with st.expander(f"{icon} {c.cq_id} — {texts[c.cq_id]}"):
            st.write(c.path or c.reason)
            kinds = list(KIND)
            now = next(q.kind for q in m.cqs if q.id == c.cq_id)
            pick = st.selectbox("The answer is", kinds, index=kinds.index(now), format_func=KIND.get, key=f"kind-{c.cq_id}-{s.revision}", disabled=not me.strip())
            if pick != now:
                act(p.set_question_kind, c.cq_id, pick, me, ok="Recorded")
            if a and a.status == "answered":
                st.caption(f"{a.rows} result(s) in the trial: " + " · ".join(a.sample))
            elif a and a.reason:
                st.caption(a.reason)
            if c.cypher:
                st.code(c.cypher, language="cypher")
    if gaps and st.button(f"Try again on {len(gaps)} open question(s)"):
        act(p.retry_gaps, spinner="Working on the open questions…", ok="Done")


def duplicates_panel(dups):
    if not dups:
        st.caption("No possible duplicate left.")
        return
    st.caption("Two elements for one concept split the facts between them, and questions then miss half of them. "
               "Keep one (the other becomes its synonym), or say they are different.")
    for d in dups:
        a, b = m.get(d.a)[1], m.get(d.b)[1]
        with st.container(border=True):
            x, y, z, w = st.columns([4, 1.4, 1.4, 1.2])
            def card(e):
                ends = f" ({e.domain} → {e.range})" if d.kind == "relation" else f" (on {e.domain})" if d.kind == "attribute" else ""
                return f"**{e.label}**{' / ' + e.translation if e.translation else ''}{ends}"
            x.markdown(f"{d.kind}: {card(a)} ≈ {card(b)}  \n:gray[{d.reason}]")
            for col, keep, gone in ((y, a, b), (z, b, a)):
                if col.button(f"Keep {keep.label}"[:40], key=f"keep-{d.key}-{keep.name}", disabled=not me.strip(), width="stretch"):
                    act(p.apply, [edit("merge", d.kind, name=gone.name, merge_into=keep.name, rationale="duplicate")], me, ok="Merged")
            if w.button("Different", key=f"apart-{d.key}", disabled=not me.strip(), width="stretch"):
                act(p.keep_apart, d.a, d.b, me, ok="Kept apart")


def issues_panel():
    for i in checks.lint(m):
        st.markdown(f"{ICON[i.severity]} **{i.element}** — {i.message}")
    for n in export.notes(m, s.config):
        st.markdown(f"⚠️ {n}")
    entries = export.catalog(m)[0]
    if entries:
        st.caption("What retrieval will be able to list")
        st.dataframe(pd.DataFrame([{"Given a": e.subject if e.direction == "forward" else e.target, "list every": e.target if e.direction == "forward" else e.subject,
                                    "through": e.relation, "for": ", ".join(e.cqs)} for e in entries]), hide_index=True, width="stretch")


def model_page():
    st.markdown("Does this structure describe your domain, and can it answer your questions?")
    if s.unmodelled:
        st.warning("Approved terms the draft did not use: " + ", ".join(s.unmodelled))
    if s.model_notes:
        with st.expander(f"What the automatic checks changed in the draft ({len(s.model_notes)})"):
            st.markdown("\n".join(f"- {n}" for n in s.model_notes))
    focus = st.selectbox("Show", ["Everything", *[c.label for c in m.classes]], label_visibility="collapsed")
    only = None
    if focus != "Everything":
        f = next(c.name for c in m.classes if c.label == focus)
        only = {f, *m.ancestors(f), *m.descendants(f)}
        only |= {x for r in m.relations if {r.domain, r.range} & only for x in (r.domain, r.range)}
    st.graphviz_chart(dot(only), width="stretch")
    dups = p.duplicates()
    q, d, i = st.tabs(["Questions", f"Possible duplicates ({len(dups)})", "Checks"])
    with q:
        questions_panel()
    with d:
        duplicates_panel(dups)
    with i:
        issues_panel()
    dirty = editor()
    if dirty:
        st.info("Save your changes before approving.")
    else:
        gaps = sum(c.status == "gap" for c in checks.coverage(m))
        approve_bar("Approve model", f"{gaps} question(s) still open." if gaps else "All graph questions are covered.")
    with st.expander("Redraft"):
        st.caption("Draft again from the vocabulary. Everything you edited (🔒) is kept; what you removed stays out.")
        if st.button("Redraft the model"):
            act(p.propose_model, spinner="Drafting…", ok="New draft ready")


# -- stop 4 -------------------------------------------------------------------
def final_page():
    if p.stale:
        st.warning("The model changed since the trial.")
    t = s.trial
    a, b, c, d = st.columns(4)
    a.metric("Questions answered", f"{sum(x.status == 'answered' for x in t.answers)} / {sum(x.status != 'text_only' for x in t.answers)}")
    b.metric("Things found", len(t.nodes))
    c.metric("Facts it cannot express", len(t.unmapped))
    d.metric("Rejected facts", len(t.violations))
    tabs = st.tabs(["Questions", "What is missing", "Extracted data", f"Standard links ({len(s.links)})", "Model"])
    with tabs[0]:
        st.caption("✅ the path returns data from your documents; check the sample yourself. ⚠️ the model is ready but the documents hold no such data.")
        questions_panel()
    with tabs[1]:
        st.markdown("**Facts in the documents the model cannot express**")
        st.dataframe(pd.DataFrame([u.model_dump() for u in t.unmapped], columns=["statement", "reason", "doc"]), hide_index=True, width="stretch")
        st.markdown("**Never used in the trial**")
        st.write(", ".join(m.get(n)[1].label for n in t.unused if m.get(n)) or "—")
        st.markdown("**Facts refused because they break the model**")
        st.write("\n".join(f"- {v}" for v in t.violations) or "—")
    with tabs[2]:
        label = {n.id: n.name for n in t.nodes}
        st.dataframe(pd.DataFrame([{"Class": n.cls, "Name": n.name, "Attributes": "; ".join(f"{k}={v}" for k, v in n.attributes.items()),
                                    "Quote": n.evidence[0].quote if n.evidence else ""} for n in t.nodes]), hide_index=True, width="stretch")
        st.dataframe(pd.DataFrame([{"From": label[e.source], "Relation": e.relation, "To": label[e.target]} for e in t.edges]), hide_index=True, width="stretch")
    with tabs[3]:
        st.caption("A link adds one line to the OWL file pointing to a standard term. Your element keeps its name, labels and "
                   "definition: nothing is merged or replaced. Compare the two definitions, not the words. Production does not "
                   "read these links today; they only matter for exchanging data with other systems. Undecided counts as refused.")
        for k in s.links:
            kind, e = m.get(k.element)
            with st.container(border=True):
                x, y = st.columns([4, 1])
                same = k.relation == "equivalent"
                verb = "means the same as" if same else "is a narrower kind of"
                x.markdown(f"**{e.label}** {verb} the standard term **{k.ref_label}**  \n:gray[{k.iri}]")
                ours, theirs = x.columns(2)
                ours.caption(f"**Yours:** {e.definition or 'no definition'}")
                theirs.caption(f"**Standard:** {k.ref_definition or 'no definition'}")
                if kind == "class":
                    written = ("owl:equivalentClass: every member of one is a member of the other" if same
                               else "rdfs:subClassOf: every member of yours is also a member of the standard term")
                else:
                    written = ("rdfs:subPropertyOf. Properties are always written this way, as production requires, "
                               "even when the meanings are the same" if same
                               else "rdfs:subPropertyOf: your property is a narrower case of the standard one")
                x.caption(f"Accepting writes {written}. {k.rationale}")
                for w in k.warnings:
                    x.warning(w)
                opts = ["pending", "accepted", "refused"]
                choice = y.radio("Decision", opts, index=opts.index(k.decision), key=f"link-{k.element}-{s.revision}",
                                 label_visibility="collapsed", disabled=not me.strip(),
                                 format_func={"pending": "Undecided", "accepted": "Accept", "refused": "Refuse"}.get)
                if choice != k.decision:
                    act(p.decide_link, k.element, choice, me, ok="Recorded")
        if not s.links:
            st.write("No link proposed. Put standard ontologies in the reference folder to get some.")
        if st.button("Propose links again"):
            act(p.propose_links, spinner="Comparing with the standards…", ok="Links updated")
    with tabs[4]:
        st.graphviz_chart(dot(None), width="stretch")
        dups = p.duplicates()
        with st.expander(f"Possible duplicates ({len(dups)})", expanded=bool(dups)):
            duplicates_panel(dups)
        dirty = editor()
    if dirty:
        st.info("Save your changes before approving.")
    elif p.stale:
        if st.button("Run the trial again", type="primary"):
            act(p.run_trial, spinner="Reading the documents with the new model…", ok="Trial updated")
    else:
        approve_bar("Approve", "A last review then looks for anything that slipped through, before the files are written.")


def fix_text(f) -> str:
    e = f.edit
    what = {"merge": f"merge {e.name} into {e.merge_into}", "remove": f"remove {e.name}", "add": f"add {e.kind} '{e.label}'"}.get(e.op)
    if not what:
        changed = [f"{k} → {v}" for k, v in e.model_dump(exclude={"op", "kind", "name", "rationale"}).items() if v not in (None, [])]
        what = f"change {e.name}: " + "; ".join(changed)
    return what


def publish_page():
    st.markdown("Last review before publishing: corrections for what may have slipped through earlier. "
                "They are all ticked: untick any you disagree with, then publish.")
    for n in s.final_notes:
        st.caption(n)
    keep = []
    for i, f in enumerate(s.fixes):
        if st.checkbox(f"**{PROBLEM.get(f.problem, f.problem)}** — {fix_text(f)}  \n:gray[{f.reason}]", value=f.accepted, key=f"fix-{s.revision}-{i}"):
            keep.append(i)
    if not s.fixes:
        st.success("Nothing to correct.")
    st.divider()
    c1, c2 = st.columns([3, 1])
    c1.caption(f"{len(keep)} of {len(s.fixes)} correction(s) will be applied in your name. Writes the OWL file, the extraction schema and the report.")
    if c2.button("Publish", type="primary", disabled=not me.strip(), width="stretch"):
        act(p.approve, me, keep, ok="Published")
    if not me.strip():
        c2.caption("Enter your name in the sidebar first.")


def published():
    st.success("Published. " + " · ".join(f"{k.replace('_', ' ')}: {v}" for k, v in s.approvals.items()))
    out = p.dir / "output"
    cols = st.columns(3)
    for col, f in zip(cols, sorted(out.iterdir())):
        col.download_button(f.name, f.read_bytes(), f.name, width="stretch")
    st.markdown((out / "report.md").read_text(encoding="utf-8"))


# -- routing ------------------------------------------------------------------
if stage == "setup":
    inputs()
elif stage == "vocabulary_review":
    vocabulary()
elif stage == "categories":
    st.info("Vocabulary approved. Next: propose the main categories of your domain.")
    if st.button("Propose the main categories", type="primary"):
        act(p.propose_categories, spinner="Proposing the main categories…", ok="Main categories proposed: check them below")
elif stage == "categories_review":
    categories_page()
elif stage == "modeling":
    st.info("Categories approved. Next: draft the model under them, find the links between things in the documents, and a path for each question.")
    if st.button("Draft the model", type="primary"):
        act(p.propose_model, spinner="Drafting…", ok="Model drafted")
elif stage == "model_review":
    model_page()
elif stage == "trial":
    st.info("Model approved. Next: fill it from your documents as a trial, and look for matching standard terms.")
    if st.button("Run the trial", type="primary"):
        act(run_trial, spinner="Trial ingestion…", ok="Trial done")
elif stage == "final_review":
    final_page()
elif stage == "checking":
    st.info("Trial approved. Next: a last review for anything that slipped through, then publishing.")
    if st.button("Run the last review", type="primary"):
        act(p.run_final_check, spinner="Last review before publishing…", ok="Last review done: check the corrections below")
elif stage == "publish_review":
    publish_page()
else:
    published()

with st.sidebar:
    order = list(STAGES)
    back = [r for r in REVIEWS if order.index(r) < order.index(stage) and (r != "final_review" or s.trial)]
    if back:
        with st.expander("Go back"):
            to = st.radio("Step", back, format_func=dict(STEPS).get)
            if st.button("Reopen this step", disabled=not me.strip()):
                act(p.reopen, to, me, ok="Reopened")
    with st.expander("Glossary"):
        for word, meaning in help.GLOSSARY.items():
            st.markdown(f"**{word}** — {meaning}")
    with st.expander("Log"):
        st.code("\n".join(runlog.tail(p.dir, 60)) or "nothing yet", language=None)
        st.caption(f"{p.dir / 'run.log'}")
    with st.expander("History"):
        for h in reversed(p.history()[-30:]):
            st.caption(f"{h['at'][:16].replace('T', ' ')} · {h['by']} · {h['action'].replace('_', ' ')} {re.sub(r'[{}]', '', str(h.get('message', '')))}")
