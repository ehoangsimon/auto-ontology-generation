# Bringing the workshop into Almia Knowledge: what remains

What has to change, why, and how, in the order I would do it. Each item names the files involved. Items marked
**(to confirm)** need a decision or information from the Almia Knowledge side. See [GUIDE.md](GUIDE.md) for how the code
works today.

Effort: S = under a day, M = a few days, L = a week or more.

## Summary

| # | Item | Blocks production | Effort |
| --- | --- | --- | --- |
| 1 | Move the code into the Almia Knowledge repository | yes | S |
| 2 | Google GenAI model provider | yes | M |
| 3 | Storage on GCS | yes | M–L |
| 4 | Document parsing from Almia's ingestion | yes | S–M |
| 5 | Background jobs on Cloud Tasks, steps under 30 minutes | yes | M |
| 6 | Sign-in, identity, access to the worker | yes | S–M |
| 7 | Angular page inside the existing interface | yes | M |
| 8 | Ingestion contract confirmed on staging | yes | S |
| 9 | One full run on a real corpus, measured | yes | M |
| 10 | Quality work: tables, rate pacing, period values, held-out trial | no | M each |
| 11 | Cleanup once integrated | no | S |
| 12 | Orchestration: keep the stage machine, or LangGraph | no | S (decision) |

---

## 1. Move the code into the Almia Knowledge repository

- **What:** the Python package `ontogen/` becomes a service (or a module of the existing API), and `web/src/app/{api,core,
  pages,shared}` becomes a lazy feature of the existing Angular app.
- **How:** copy with history if wanted (`git subtree` or `git filter-repo` from this repository), keep `tests/` and
  `examples/mediatheque/` (the demo is the tests' fixture). Add the Python dependencies to Almia's project file:
  `pydantic`, `rdflib`, `fastapi`, `python-docx` (and `google-cloud-tasks`, `grpcio` for jobs). Streamlit, LiteParse,
  `openai` are not needed in production (see 11).
- **(to confirm)** one service of its own, or routes added to an existing FastAPI app.

## 2. Google GenAI model provider

The production pipeline uses Google's Gen AI library (`google-genai`). Everything model-related goes through one
method, so this is one new class in `ontogen/llm.py`.

- **What to write:** `GenAILLM` with the same interface as `OpenAILLM`: `complete(task, key, system, user, schema)`,
  `embed(texts)`, `workers`, `batch_lines`.
- **How:**

  ```python
  from google import genai
  from google.genai import types

  client = genai.Client(vertexai=True, project=PROJECT, location=LOCATION)  # or api_key=... as Almia does
  response = client.models.generate_content(
      model=model,
      contents=user,
      config=types.GenerateContentConfig(
          system_instruction=system,
          response_mime_type="application/json",
          response_schema=schema,          # the Pydantic class
          temperature=0.2,
      ),
  )
  parsed = response.parsed                 # an instance of `schema`, or None
  usage = response.usage_metadata          # prompt_token_count, candidates_token_count
  ```

  Keep what `OpenAILLM.complete` does around the call: the cache file (same key, with provider `"genai"`), the log lines,
  `FAST_TASKS` on the fast model, retries on rate limits (`google.genai.errors.APIError` with code 429 / RESOURCE_EXHAUSTED,
  waiting with backoff), `SchemaError` when `parsed` is `None` or the finish reason is `MAX_TOKENS`.
- **Embeddings:** `client.models.embed_content(model=EMBEDDING_MODEL, contents=texts)` restores semantic search for
  standard links (`reference.candidates`), which Groq could not offer.
- **Schemas:** Gemini's `response_schema` supports a subset of JSON Schema. Check each schema used with a model
  (`TermDraft`, `Consolidated`, `Merge`, `Categories`, `ClassesDraft`, `Audit`, `AttributesDraft`, `ChunkFacts`, `Grouped`,
  `EditList`, `CQMapping`, `Wordings`, `Pairs`, `FinalDraft`, `TrialDraft`, `LinkDrafts`): `Optional`, `Literal` and nested
  lists are fine; avoid `dict` fields and defaults in them (none of these have any). Run the demo once with replay off on a
  small document to see every schema accepted.
- **Sizing:** Vertex quotas are far above Groq's free tier. Set the provider's `chunk_chars` to ~12,000, `batch_lines` to
  ~150–300, `workers` to 4–8 and no tokens-per-minute cap; fewer, larger calls mean better consolidation and faster runs.
- **Provider entry:** add `"genai"` to `PROVIDERS` with the model names Almia uses for long reasoning (main) and for cheap
  per-chunk extraction (fast). **(to confirm)** model names, project and region, Vertex or API key.
- **Test:** copy `tests/test_io.py`'s Groq tests (cache, wait on rate limit, daily quota, malformed answer) with a fake
  client.
- **Data:** with Vertex in the company's project, documents stay within the approved perimeter. Remove the Groq key.

## 3. Storage on GCS

Today a project is a folder on the local disk (section 4 of GUIDE.md). On Cloud Run each instance has its own disk, so
state, cache and job status must move to the bucket. The bucket name is already in Almia Knowledge's `.env`.

- **What:** a small storage interface, and every file access goes through it.

  ```python
  class Store(Protocol):
      def read(self, path: str) -> bytes | None: ...
      def write(self, path: str, data: bytes, if_generation: int | None = None) -> int: ...  # returns the new generation
      def append_line(self, path: str, line: str) -> None: ...
      def list(self, prefix: str) -> list[str]: ...
      def delete(self, path: str) -> None: ...
  ```

  `LocalStore` (today's behaviour, for development and tests) and `GcsStore` (`google-cloud-storage`).
- **Where it is used:**
  - `project.py`: `state.json` (read, and `_save` with `if_generation`, which replaces the revision check: GCS refuses the
    write if someone else wrote in between), `history.jsonl`, `documents/`, `output/`, `list_projects`, `create_demo`;
  - `llm.py`: `cache/<hash>.json` (read before calling, write after);
  - `tasks.py`: `job.json` (also with `if_generation`, so two workers cannot both start a job);
  - `runlog.py`: logs go to Cloud Logging with the project name as a label; `tail` reads them back from there, or from a
    `run.log` object rewritten every few lines;
  - `parsing.py`: documents are read from the bucket (download to a temporary file when a parser needs a path).
- **Layout (to confirm):** `gs://<bucket>/ontologies/<project>/{state.json, history/<timestamp>.json, documents/…,
  cache/…, output/…}`. GCS has no append: either one object per history entry, or rewrite `history.jsonl` with a
  generation check.
- **Publishing:** `_export` writes `output/` and also copies the OWL to the path ingestion reads for the domain.
  **(to confirm)** that path and its naming (one OWL per domain? versioned?).
- **Test:** run the whole test suite against `LocalStore`, and `test_flow` once against a fake GCS (or a test bucket).

## 4. Document parsing from Almia's ingestion

Almia Knowledge already has a parsing section for document ingestion. The workshop needs only one function from it.

- **Contract:** `parsing.parse_document(path, language) -> list[tuple[int, str]]`, the text of each page, in order, and an
  error rather than a silently empty page. Everything else (chunking, quotes, page numbers in citations) builds on it.
- **How:** replace the body of `parse_document` with a call to Almia's parser, converting its output to pages. If it
  returns tables as structured data, keep them (item 10a).
- **Then:** drop LiteParse from the dependencies; keep `parse_questions` and `chunk_document`.
- **(to confirm)** the parser's entry point and output format.

## 5. Background jobs on Cloud Tasks, steps under 30 minutes

`ontogen/tasks.py` already creates Cloud Tasks HTTP tasks (and works with the emulator), see GUIDE.md section 10.

- **Configuration:** a queue per environment, `ONTOGEN_TASKS_QUEUE`, `ONTOGEN_WORKER_URL`, `ONTOGEN_TASKS_SERVICE_ACCOUNT`;
  locally the emulator with `CLOUD_TASKS_EMULATOR_HOST`. Install `.[gcp]`.
- **30-minute limit:** Cloud Tasks waits at most 30 minutes for an HTTP task. With Vertex quotas most steps fit, but the
  model step on a large corpus may not. Two options:
  - split the long steps into sub-tasks that each finish under the limit (the vocabulary: one task per document, then
    consolidation; the model: draft, then relations, then questions), each task enqueuing the next, with the job record
    tracking the sequence. The cache makes each sub-task idempotent;
  - or run the steps as Cloud Run Jobs started by the task (no time limit).
  **(to confirm)** which one fits Almia's infrastructure.
- **Retries:** the queue's retry policy can stay on: a retried step reuses every cached answer. Use `job.json` with a
  generation check (item 3) so a retry and a slow first attempt cannot both run.

## 6. Sign-in, identity, access to the worker

- The API trusts the `by` field sent by the page. In Almia, take the reviewer's identity from the SSO token on each
  request and ignore `by` (one dependency in FastAPI that sets it); keep it in the history.
- `POST /tasks/run` must accept only the queue's service account (Cloud Run IAM, or verify the OIDC token).
- **(to confirm)** roles: who may create an ontology, who may approve, who may only read.

## 7. Angular page inside the existing interface

- Copy `web/src/app/{api,core,pages,shared}` under a lazy route of the existing app (`app.routes.ts` shows the routes),
  behind its authentication guard; add the entry point at the top of the perimeter/database screens.
- Replace `UserService` with the signed-in user; set `apiUrl` in the environment; set `demo: false`.
- Theme: `core/theme.ts` is a Lara preset in the brand colours. If the host app or `@ag2rlamondiale/ogi-lib` already
  provides the preset, drop it and keep only `styles.scss`'s variables (or map them to ogi-lib's).
- The neighbour graph uses Sigma 3 and Graphology, already in the app; check the versions match.
- Add end-to-end tests on the demo (the flow from inputs to publication is the scenario already checked by hand).

## 8. Ingestion contract confirmed on staging

`tests/test_contract.py` checks the OWL with copies of the two loaders; a real staging run must confirm the rest
(see DESIGN.md, "To confirm before connecting to production"):

- listing a superclass ("tous les ouvrages") misses nodes of its subclasses, because nodes carry only their most
  specific label: write ancestor labels at ingestion, or expand subclasses in the catalogue query;
- `matching[0]`: two relations listing the same class compete in no fixed order;
- `extractable` is read by neither loader; `allowedValue` is new; two `rdfs:label` (French and English) and
  `xml:lang` tags must be accepted by every reader;
- local names (`FONDS_D_INVESTISSEMENT`) are what ingestion uses as node types.

## 9. One full run on a real corpus, measured

- Run the whole flow (all five stops) on the funds reports with the Google provider.
- Build a small reference set with the domain expert: the facts expected from 2–3 pages, 20–30 lines. Add a scoring
  script that compares the trial's entities and links with it, so each change is measured.
- Keep the expert's decisions (accepted, edited, refused proposals, in `history.jsonl`): they show where the models are
  wrong most often.

## 10. Quality work (after integration)

a. **Tables.** Reports are mostly tables; flattening them loses which value belongs to which row. Keep tables whole in
   one chunk, repeat the header row when a table must be split, and write each row as "column: value; …".
b. **Rate pacing.** Count tokens per minute and wait before calling instead of being refused; when the main model's
   daily quota is spent, fall back to the fast model for per-chunk tasks; show the estimated cost before starting a step.
   Less needed with Vertex quotas.
c. **Values that change every period.** A check that flags numeric attributes on a stable class reported period by
   period (NAV, TVPI), so the draft proposes a dated class rather than leaving it to the last review.
d. **Held-out trial.** Run the trial on a document not used to build the model.
e. **Trial feedback.** Recurring "missing attribute" and `unmapped` facts become proposed edits at stop 3, not only at
   stop 4.

## 11. Cleanup once integrated

- Remove `app.py`, `ontogen/jobs.py`, `.streamlit/` and `tests/test_app.py` once the Angular page is in use.
- Keep or remove the Groq, OpenAI and Ollama providers (they are useful for local work without Vertex access).
- Remove LiteParse once Almia's parser is plugged in.

## 12. Orchestration: keep the stage machine, or LangGraph

The workshop does not use LangGraph: its flow is linear with waits for the expert, so the stage field in `state.json`,
the step methods of `Project` and the model cache do what LangGraph and its checkpointer did (GUIDE.md section 3).
Recommendation: keep it. If Almia's conventions require LangGraph, each step method becomes a node and each review
stage an interrupt; the step code does not change. **(to confirm)**

---

## Questions to settle together

1. Separate service, or routes in an existing API? (1)
2. Gemini model names, project, region; Vertex or API key? (2)
3. Bucket layout, and where ingestion reads the published OWL? (3)
4. Entry point and output of Almia's parser? (4)
5. Long steps: sub-tasks, or Cloud Run Jobs? (5)
6. Roles: who creates, who approves? (6)
7. Theme from ogi-lib, or the preset here? (7)
8. Who on the ingestion side confirms the contract points? (8)
9. LangGraph required, or the stage machine accepted? (12)
