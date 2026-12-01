"""Parsers and the OpenAI adapter (stubbed: no network, no key)."""
import types

import docx
import httpx
import openai
import pytest

from ontogen import llm, parsing
from ontogen.vocabulary import ChunkTerms


def test_docx_keeps_tables(tmp_path):
    d = docx.Document()
    d.add_paragraph("Un contrat collectif.")
    t = d.add_table(1, 2)
    t.cell(0, 0).text, t.cell(0, 1).text = "Garantie", "100 %"
    d.save(tmp_path / "a.docx")
    text = parsing.parse_document(tmp_path / "a.docx")[0][1]
    assert "contrat collectif" in text and "Garantie | 100 %" in text


def make_pdf(path, lines):
    content = "BT /F1 14 Tf 72 720 Td " + " ".join(f"({x}) Tj 0 -24 Td" for x in lines) + " ET"
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            f"<< /Length {len(content)} >>\nstream\n{content}\nendstream",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()
    path.write_bytes(out)


def test_pdf(tmp_path):
    make_pdf(tmp_path / "a.pdf", ["Le contrat couvre une garantie.", "Deuxieme ligne."])
    pages = parsing.parse_document(tmp_path / "a.pdf")
    assert pages[0][0] == 1 and "contrat couvre une garantie" in pages[0][1]


def test_empty_document_is_refused(tmp_path):
    (tmp_path / "a.txt").write_text("  \n")
    with pytest.raises(parsing.ParseError):
        parsing.parse_document(tmp_path / "a.txt")


@pytest.fixture
def groq(tmp_path, monkeypatch):
    monkeypatch.setenv("ONTOLOGY_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "test-value")
    for k in ("ONTOLOGY_LLM_MODEL", "ONTOLOGY_FAST_MODEL"):
        monkeypatch.delenv(k, raising=False)
    x = llm.OpenAILLM(tmp_path)
    x.waits, x.calls, x.script = [], [], []
    monkeypatch.setattr(llm.time, "sleep", x.waits.append)

    def parse(**kw):
        x.calls.append(kw)
        step = x.script.pop(0) if x.script else ChunkTerms(terms=[])
        if isinstance(step, Exception):
            raise step
        return types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(parsed=step))])

    x.client = types.SimpleNamespace(chat=types.SimpleNamespace(completions=types.SimpleNamespace(parse=parse)))
    return x


def ask(x, task="extract_terms"):
    return x.complete(task, "k", "s", "u", ChunkTerms)


def http_error(cls, status, message="no", headers=None):
    request = httpx.Request("POST", "http://x")
    return cls(message, response=httpx.Response(status, headers=headers, request=request), body=None)


def test_cache_and_model_choice(groq):
    ask(groq), ask(groq), ask(groq, "draft_model")
    assert [c["model"] for c in groq.calls] == ["openai/gpt-oss-20b", "openai/gpt-oss-120b"]
    assert "store" not in groq.calls[0] and groq.embed(["a"]) is None


def test_short_rate_limit_waits_as_told(groq):
    groq.script = [http_error(openai.RateLimitError, 429, headers={"retry-after": "7"})]
    ask(groq)
    assert groq.waits == [7.5] and len(groq.calls) == 2


def test_daily_quota_stops_with_an_explanation(groq):
    groq.script = [http_error(openai.RateLimitError, 429, headers={"retry-after": "3000"})]
    with pytest.raises(llm.LLMError, match="50 min.*gardées"):
        ask(groq)
    assert groq.waits == []


def test_gives_up_eventually(groq):
    groq.script = [http_error(openai.InternalServerError, 500) for _ in range(20)]
    with pytest.raises(llm.LLMError, match="plusieurs essais"):
        ask(groq)
    assert len(groq.calls) == 8


def test_other_errors_are_explained(groq):
    for script, match in (([http_error(openai.APIStatusError, 413)], "trop grande"),
                          ([http_error(openai.BadRequestError, 400, "bad model")], "bad model"),
                          ([None], "pas renvoyé de réponse exploitable")):
        groq.script = script
        with pytest.raises(llm.LLMError, match=match):
            ask(groq)
    groq.script = [http_error(openai.BadRequestError, 400, "json_validate_failed")]
    ask(groq)  # retried


def test_small_model_breaking_the_schema_falls_back_to_the_large_one(groq):
    groq.script = [http_error(openai.BadRequestError, 400, "Generated JSON does not match the expected schema") for _ in range(3)]
    ask(groq)
    assert [c["model"] for c in groq.calls][-2:] == ["openai/gpt-oss-20b", "openai/gpt-oss-120b"]


def test_answer_budget_fits_the_plan(groq):
    ask(groq)
    assert 6_000 < groq.calls[0]["max_completion_tokens"] < 8_000
    with pytest.raises(llm.LLMError, match="ONTOLOGY_TPM"):
        groq.complete("t", "k", "s", "x" * 24_000, ChunkTerms)


def test_invented_synonyms_are_dropped():
    from ontogen.schema import CQ, Chunk
    from ontogen.vocabulary import Consolidated, TermDraft, propose

    class Fake:
        workers, batch_lines = 1, 9

        def complete(self, task, key, system, user, schema):
            if task == "extract_terms":
                return ChunkTerms(terms=[TermDraft(label="Livre", kind="class", definition="", quote="un livre", synonyms=["romance", "Ouvrages", "a"])])
            return Consolidated(terms=[])

    terms = propose(Fake(), [Chunk(id="d#1", doc="d", page=1, text="Il a un livre, parmi les ouvrages.")], [CQ(id="CQ1", text="?")], "fr")
    assert terms[0].synonyms == ["Ouvrages"]


def test_provider_choice(monkeypatch):
    for k in ("ONTOLOGY_PROVIDER", "GROQ_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    assert llm.provider().name == "openai"
    monkeypatch.setenv("GROQ_API_KEY", "x")
    assert llm.provider().name == "groq"
    monkeypatch.setenv("ONTOLOGY_PROVIDER", "grok")
    with pytest.raises(llm.LLMError, match="grok"):
        llm.provider()


def test_local_ollama(tmp_path, monkeypatch):
    from ontogen.modeling import ClassesDraft

    monkeypatch.setenv("ONTOLOGY_PROVIDER", "ollama")
    for k in ("GROQ_API_KEY", "OLLAMA_HOST", "OLLAMA_NUM_CTX", "ONTOLOGY_LLM_MODEL", "ONTOLOGY_FAST_MODEL"):
        monkeypatch.delenv(k, raising=False)
    sent, replies = [], [
        httpx.Response(200, json={"message": {"content": "{not json"}, "done_reason": "stop"}),
        httpx.Response(200, json={"message": {"content": '{"classes": []}'}, "done_reason": "stop"}),
        httpx.Response(404, json={"error": "model not found"}),
    ]
    monkeypatch.setattr(httpx, "post", lambda url, json, timeout: sent.append((url, json)) or replies.pop(0))
    local = llm.OpenAILLM(tmp_path)  # no key needed
    assert local.complete("draft_classes", "1", "s", "u", ClassesDraft).classes == []  # one retry
    assert sent[0][0] == "http://localhost:11434/api/chat" and sent[0][1]["options"]["num_ctx"] == 16_384
    assert local.complete("draft_classes", "1", "s", "u", ClassesDraft).classes == []  # cached
    with pytest.raises(llm.LLMError, match="ollama pull qwen3:4b"):
        local.complete("draft_classes", "2", "s", "other", ClassesDraft)


def test_missing_key_is_explained(tmp_path, monkeypatch):
    monkeypatch.setenv("ONTOLOGY_PROVIDER", "groq")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(llm.LLMError, match="GROQ_API_KEY"):
        llm.OpenAILLM(tmp_path)


def test_batched_consolidation_loses_nothing():
    """More candidates than one call can hold: batches, then one cross-batch merge."""
    from ontogen.schema import CQ, Chunk
    from ontogen.vocabulary import Consolidated, Merge, Same, TermDraft, TermGroup, propose

    labels, calls = [f"Terme {c}" for c in "abcdefg"], []

    class Fake:
        workers, batch_lines = 1, 3

        def complete(self, task, key, system, user, schema):
            if task == "extract_terms":
                return ChunkTerms(terms=[TermDraft(label=x, kind="class", definition="", synonyms=[], quote=x) for x in labels])
            if task == "merge_batches":
                return Merge(same=[Same(ids=["g0", "g4", "g99"]), Same(ids=["g4", "g5"])], missing=[])
            calls.append(user)
            rows = [r.split(" | ") for r in user.split("synonyms)\n")[1].splitlines()]
            assert len(rows) <= 3
            return Consolidated(terms=[TermGroup(label=r[2], kind="class", definition="", member_ids=[r[0]],
                                                 cq_ids=[], in_scope=True, note="") for r in rows if not (len(calls) == 1 and r[2] == "Terme b")])

    terms = propose(Fake(), [Chunk(id="d#1", doc="d", page=1, text=" ".join(labels))], [CQ(id="CQ1", text="?")], "fr")
    assert sorted(x for t in terms for x in [t.label, *t.synonyms]) == sorted(labels)
    assert len(terms) == 6 and all(t.in_scope for t in terms)  # the forgotten one was handed back
    assert len(calls) == 4


def test_log_tells_what_happens_without_document_text(groq, tmp_path):
    from ontogen import runlog
    groq.log = runlog.project_logger(tmp_path)
    groq.script = [http_error(openai.RateLimitError, 429, headers={"retry-after": "7"})]
    groq.complete("extract_terms", "doc.pdf#3", "system text", "TEXTE CONFIDENTIEL", ChunkTerms)
    groq.complete("extract_terms", "doc.pdf#3", "system text", "TEXTE CONFIDENTIEL", ChunkTerms)
    log = "\n".join(runlog.tail(tmp_path))
    assert "doc.pdf#3" in log and "attente de 7 s" in log and "repris d'une exécution précédente" in log
    assert "CONFIDENTIEL" not in log and "test-value" not in log


def test_projects_have_separate_logs(tmp_path):
    from ontogen import runlog
    for n in ("a", "b"):
        (tmp_path / n).mkdir()
        runlog.project_logger(tmp_path / n).info("only %s", n)
        runlog.project_logger(tmp_path / n)  # asking twice must not double the lines
    assert [x.split("  ")[1] for x in runlog.tail(tmp_path / "a")] == ["only a"]


def test_one_step_at_a_time(tmp_path, monkeypatch):
    import threading
    import time
    from ontogen import tasks
    for k in ("ONTOGEN_TASKS_QUEUE", "ONTOGEN_WORKER_URL"):
        monkeypatch.delenv(k, raising=False)
    gate = threading.Event()
    tasks.enqueue("p", tmp_path, "x", "Première étape", gate.wait)
    with pytest.raises(RuntimeError, match="déjà en cours"):
        tasks.enqueue("p", tmp_path, "y", "Deuxième", gate.wait)
    gate.set()
    for _ in range(100):
        if not tasks.busy(tmp_path):
            break
        time.sleep(0.02)
    assert tasks.read(tmp_path).status == "done"
    tasks.enqueue("p", tmp_path, "z", "Étape qui échoue", lambda: 1 / 0)
    for _ in range(100):
        if not tasks.busy(tmp_path):
            break
        time.sleep(0.02)
    job = tasks.read(tmp_path)
    assert job.status == "failed" and "division" in job.error
    log = (tmp_path / "run.log").read_text()
    assert "▶ Étape qui échoue" in log and "arrêt après" in log


def test_cross_batch_merge_never_blocks_the_vocabulary():
    """Seen on a real 64-page document: hundreds of terms, and the merge call fails."""
    from ontogen.vocabulary import TermGroup, _across, MERGE_LINES

    def group(label, kind="class", ids=(), cqs=()):
        return TermGroup(label=label, kind=kind, definition="", member_ids=list(ids), cq_ids=list(cqs), in_scope=True, note="")

    class Broken:
        sizes = []

        def complete(self, task, key, system, user, schema):
            self.sizes.append(len(user.split("TERMS\n")[1].splitlines()))
            raise llm.SchemaError("cut off")

    groups = [group(f"Terme numero {i}", ids=[f"t{i}"]) for i in range(300)]
    groups += [group("Part", ids=["p1"]), group("Parts", ids=["p2"], cqs=["CQ1"]), group("part", kind="attribute", ids=["p3"]), group("Parts")]
    before = sorted(i for g in groups for i in g.member_ids)
    out = _across(Broken(), groups, "h", "fr")
    assert len(out) == 302 and max(Broken.sizes) <= MERGE_LINES
    part = next(g for g in out if g.label == "Part" and g.kind == "class")
    assert part.member_ids == ["p1", "p2"] and part.cq_ids == ["CQ1"]
    assert sorted(i for g in out for i in g.member_ids) == before


def test_quotes_survive_pdf_layout_but_not_invention():
    from ontogen.schema import Chunk
    from ontogen.vocabulary import verify
    c = Chunk(id="d#1", doc="d", page=1, text="| **Actif net** | 12 M€ |\nLe fonds d\u2019investis-\nsement est ouvert.")
    assert verify("Actif net 12 M€", c).verified
    assert not verify("Actif brut 12 M€", c).verified
    assert not verify("ctif net 12", c).verified
