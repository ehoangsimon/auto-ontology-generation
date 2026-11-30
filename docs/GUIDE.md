# How the ontology workshop works

A guide to the code and to every function it offers, for whoever continues the work. The README says how to run it;
[INTEGRATION.md](INTEGRATION.md) lists what remains to bring it into Almia Knowledge; [DESIGN.md](DESIGN.md) explains
why it differs from the earlier pipeline.

Contents

1. [What it does](#1-what-it-does)
2. [The pieces and how they talk](#2-the-pieces-and-how-they-talk)
3. [Orchestration (and why there is no LangGraph)](#3-orchestration-and-why-there-is-no-langgraph)
4. [What a project is: data and files](#4-what-a-project-is-data-and-files)
5. [The workflow, step by step](#5-the-workflow-step-by-step)
6. [Typed edits: the only way a model changes](#6-typed-edits-the-only-way-a-model-changes)
7. [Deterministic checks](#7-deterministic-checks)
8. [What is published](#8-what-is-published)
9. [Model access (`llm.py`)](#9-model-access-llmpy)
10. [Background jobs and logs](#10-background-jobs-and-logs)
11. [REST API](#11-rest-api)
12. [The Angular page](#12-the-angular-page)
13. [Streamlit prototype and command line](#13-streamlit-prototype-and-command-line)
14. [Tests and the demo](#14-tests-and-the-demo)
15. [Configuration](#15-configuration)
16. [Known limits](#16-known-limits)

---

## 1. What it does

Given 2–5 documents of a business domain and the questions a knowledge base must answer about it (competency
questions, CQs), it builds the **domain ontology**: the classes, relations and attributes that ingestion uses to turn
documents into a property graph (FalkorDB), and that retrieval uses to answer questions. A domain expert, who is not an
ontologist, decides at five stops. Between stops, models propose and code checks.

Output: `<prefix>.owl` (read by the production `catalog_schema_loader` and `extraction_schema_loader`),
`extraction_schema.json` (a compact schema for extraction prompts) and `report.md`.

Principles, which every module follows:

- **Models propose, code decides.** A model never writes the model directly: it returns typed edits, and
  `edits.apply_edits` accepts or refuses each one with a reason.
- **Nothing the expert decided is undone silently.** An element the expert edited or approved is `locked`; an element
  the expert removed is remembered in `rejected` and never proposed again.
- **Every model answer is cached by content.** An interrupted step resumes and only pays for what is missing.
- **Evidence.** Terms and relations carry quotes from the documents, checked against the text.

## 2. The pieces and how they talk

```
Angular page (web/)  ──HTTP──►  REST API (ontogen/api.py)  ──►  Project service (ontogen/project.py)
Streamlit (app.py)  ───────────────────────────────────────►        │  one method per operation; owns the state
CLI (ontogen/cli.py) ──────────────────────────────────────►        │
                                                                     ├─ steps:  vocabulary.py, modeling.py, facts.py,
Cloud Tasks ──POST /tasks/run──► api.worker ─► tasks.execute ─►      │          review.py, trial.py, reference.py
                                                                     ├─ rules:  edits.py (typed edits), checks.py
                                                                     ├─ output: export.py
                                                                     └─ edges:  llm.py (models), parsing.py (documents),
                                                                                files under projects/<name>/ (storage)
```

| Module | Lines | Role |
| --- | --- | --- |
| `schema.py` | ~320 | Every data type (Pydantic). One `State` per project. |
| `project.py` | ~470 | The workflow: stages, what each operation is allowed to do, approvals, export. |
| `edits.py` | ~250 | Applies typed edits with guards (locks, rejections, cycles, duplicates). |
| `checks.py` | ~290 | Structural checks, duplicates, CQ coverage, Cypher skeletons. No model calls. |
| `vocabulary.py` | ~230 | Step 1: terms from documents, consolidation, quote checks. |
| `modeling.py` | ~520 | Steps 2–3: main categories, drafting, class check, hierarchy, CQ mapping, instructions. |
| `facts.py` | ~200 | Relations from links found between named things in the documents. |
| `review.py` | ~250 | Labels in two languages, duplicate search, last review before publishing. |
| `trial.py` | ~200 | Trial ingestion and answering each CQ on the trial graph. |
| `reference.py` | ~225 | Optional links to standard ontologies. |
| `export.py` | ~205 | OWL file, catalogue annotations, extraction schema. |
| `llm.py` | ~300 | Model providers, cache, retries, demo replay. |
| `parsing.py` | ~110 | Documents → pages → chunks; question files. |
| `tasks.py` | ~130 | Background jobs: Cloud Tasks, emulator, or a thread. |
| `jobs.py`, `runlog.py` | ~85 | Streamlit's in-process jobs; the per-project log. |
| `help.py` | ~150 | Help texts and glossary (French), served at `GET /help`. |
| `api.py`, `cli.py`, `app.py` | | The three front doors. |

## 3. Orchestration (and why there is no LangGraph)

The earlier pipeline used LangGraph with a SQLite checkpoint. This one has **no orchestration framework**: the flow is
linear, with waits for the expert, so it is a **state machine held in the project's state**:

```
setup ─► [vocabulary_review] ─► categories ─► [categories_review] ─► modeling ─► [model_review]
      ─► trial ─► [final_review] ─► checking ─► [publish_review] ─► published
```

- `State.stage` says where a project is. Stages in brackets (`project.REVIEWS`) wait for the expert; the others are
  "a step must run".
- Each step is a plain method of `Project`: `propose_vocabulary`, `propose_categories`, `propose_model`,
  `propose_links` + `run_trial`, `run_final_check`. Each checks it is allowed at the current stage (`_require`), does its
  work, sets the next stage, saves.
- `Project.approve(by)` moves from a review stage to the next running stage (and, at the last stop, applies the accepted
  corrections and exports). `Project.reopen(stage, by)` goes back to an earlier stop; validated elements stay validated.
- Who runs a step: the API's job system (`tasks.py`, section 10), or the CLI's `advance()`, or Streamlit's `jobs.py`.
  The page chains "approve, then start the next step" so the expert only ever approves.
- Durability, the job of LangGraph's checkpointer, comes from two things: `state.json` is rewritten atomically after
  each step with a revision number (a concurrent change is refused), and every model answer is in `cache/`, so a step
  that dies halfway is simply run again.

| LangGraph concept | Here |
| --- | --- |
| Graph state | `schema.State`, one JSON file |
| Nodes | `Project` step methods |
| Edges | the stage transitions in each method and in `approve` |
| `interrupt_before` (human in the loop) | the review stages; nothing runs until `approve` |
| Checkpointer | atomic `state.json` + content-addressed model cache |
| Resuming a failed run | run the same step again; cached answers are free |

If Almia requires LangGraph for consistency, each step method can become a node and each review stage an
interrupt, without touching the step code. It would add a dependency and a second copy of the state, which is why it
was not done.

## 4. What a project is: data and files

### Files (one folder per project, `projects/<name>/`, or `ONTOGEN_PROJECTS`)

| Path | Content | Written by |
| --- | --- | --- |
| `state.json` | the whole `State` (below), with a `revision` counter | `Project._save` (atomic replace; refused if the revision on disk moved) |
| `history.jsonl` | one line per decision: who, when, what | `Project._log` |
| `documents/` | the uploaded documents | `add_document` |
| `cache/<sha256>.json` | one file per model answer | `llm.OpenAILLM.complete` |
| `run.log` | progress of steps, never document text or keys | `runlog` |
| `job.json` | the current/last background job | `tasks` |
| `output/` | the published files | `Project._export` |
| `reference/` | optional per-project standard ontologies (else the shared `reference/`) | user |
| `replay.txt` | demo projects only: where the canned answers are | `create_demo` |

### `State` (schema.py)

| Field | Meaning |
| --- | --- |
| `config` | title, namespace (ends with `#`), prefix, `language` (labels), `second_language` (translations; empty = English, or French for an English project), `annotation_namespace` (must match the production loaders) |
| `stage` | see section 3 |
| `questions` | the CQs as supplied |
| `chunks` | the documents cut into parts (`id = "<doc>#<n>"`, first page, text) |
| `terms` | the vocabulary (stop 1) |
| `categories` | the main categories (stop 2) |
| `model` | the ontology (`OntologyModel`) |
| `unmodelled` | approved terms the draft did not use |
| `model_notes` | what the automatic checks changed while drafting |
| `duplicates` | duplicate pairs found by a model (code finds others on the fly) |
| `links` | proposed links to standard terms, each `pending` / `accepted` / `refused` |
| `trial`, `trial_signature` | the trial result and the structure it ran on (`Project.stale` compares) |
| `fixes`, `final_notes` | the last review's corrections and notes |
| `approvals` | who approved each stop, and when |

### The model (`OntologyModel`)

- `classes: OntClass` (one `parent` at most), `relations: Relation` (one `domain`, one `range`),
  `attributes: Attribute` (one `domain`, a `datatype`, optional `allowed_values`).
- Every element (`Element`): `name` (local name, `SCREAMING_SNAKE`, stable once created), `label` (project language),
  `translation` (second language), `synonyms` / `translation_synonyms`, `definition`, `evidence` (quotes),
  `origin` (`document`, `cq`, `llm`, `expert`, `category`), `locked`, `rationale`.
- `cqs`: each question mapped to a path: `anchor` class, `steps` (relation + direction), `attributes`, `kind`
  (`enumerate`, `lookup`, `aggregate`, `text_only`), `kind_set` when the expert chose the kind.
- `rejected`: what the expert removed (never proposed again). `examples`: instance names from the vocabulary (a label
  containing one is flagged). `kept_apart`: pairs the expert said are not duplicates.

### Terms (`Term`)

`label`, `kind` (`class`, `relation`, `attribute`, `instance`), `definition`, `synonyms`, `evidence`, `cq_ids` (questions
needing it), `in_scope` (kept), `note` (why kept or set aside), `origin` (`document`, `cq`, `expert`).

## 5. The workflow, step by step

For each step: what triggers it, what it does, which model calls it makes, what code decides, and what the expert can
do at the stop that follows. Model calls are named `task/key`; the task name decides the model (the smaller "fast" model
for per-chunk tasks) and is shown in the log.

### 5.0 Inputs (`setup`)

- `add_document`, `remove_document`: PDF, DOCX, TXT, MD in `documents/`.
- `set_questions`: one question per line, or a CSV with a `question` column (`parsing.parse_questions`); numbering is
  stripped, ids are `CQ1…`.
- Documents are parsed when the vocabulary step starts: `parsing.parse_document` returns `[(page, text)]` (LiteParse for
  PDF, `python-docx` for Word), then `chunk_document` packs paragraphs up to the provider's `chunk_chars`
  (5,000 characters for Groq) and records the first page of each chunk. **To do:** use Almia's parser instead.

### 5.1 Vocabulary (`propose_vocabulary` → stop 1 `vocabulary_review`)

`vocabulary.propose`:

1. `extract_terms/<chunk id>` (fast model, in parallel): each chunk gives terms with kind, definition, synonyms used
   in this text, and a quote.
2. Code groups identical wordings (accents, case, plurals ignored), keeps only synonyms that really occur in the
   documents, and checks each quote against its chunk (`verify`: same words in the same order).
3. `consolidate_terms/<n>` (main model, batches of `batch_lines` candidates, alphabetical so variants share a batch):
   groups candidates into concepts, sets `in_scope`, the questions needing each, and a note. Up to three rounds hand
   back candidates the model forgot.
4. `merge_batches/<kind>-<n>`: joins concepts named separately in different batches; adds concepts a question needs and
   nothing covers. If this fails, the step still succeeds (only the cross-batch merge is skipped).
5. Nothing disappears: a candidate never consolidated is shown, set aside, with "à vérifier".

At the stop, the expert keeps or sets aside terms, edits label / kind / definition / synonyms, adds terms, merges two
terms (`merge_terms`: one becomes a synonym of the other). Approving needs at least one kept class.

### 5.2 Main categories (`propose_categories` → stop 2 `categories_review`)

`modeling.propose_categories`: one call `propose_categories/*` with the title, the questions and the kept classes and
instances. Returns 8–15 broad kinds of things with a definition and the terms they cover. Code splits labels that join
two concepts ("Document et rapport" → "Document", synonym "rapport") and drops duplicate labels.

The expert renames, switches off, adds, then approves. `category_classes` turns each kept category into a **locked**
top class with `origin = "category"`.

### 5.3 Model draft (`propose_model` → stop 3 `model_review`)

`modeling.draft`, then three more passes:

1. **Classes** (`draft_classes/<n>`, batches of class terms): each class goes under a category or another class. Code
   splits two-concept labels and attaches the source terms (synonyms, quotes) to the class.
2. **Class check** (`audit_classes/<n>`, `modeling.audit`): each drafted class is judged `type`, `duplicate`, `value`,
   `role` or `section`. Code acts: duplicate → merge; section → remove; value → remove and add an attribute on the
   owning class; role → remove and add a relation. A class with subclasses is never changed. Each change becomes a line
   of `model_notes`.
3. **Attributes** (`draft_attributes/<n>`, batches of attribute terms).
4. **Relations from evidence** (`facts.relations`):
   - `extract_facts/<chunk id>` (fast model): links between two named things, `subject (class) — verb phrase —
     object (class)`, with the quote;
   - code keeps facts whose two classes exist, groups them by phrase, numbers the phrases;
   - `group_relations/<n>`: the model merges phrases meaning the same into relations with a domain and range;
   - code checks each relation against its facts: turns it the way its own phrase runs, widens its ends to the most
     specific classes that hold every example, refuses it if no example fits, and stores the quotes as evidence.
   Relations without any example are not created; facts whose ends are not classes are counted in a note.
5. **Hierarchy** (`hierarchy/*`, `refine_hierarchy`): may only move or add classes; a parent that is already linked by a
   relation is refused ("a copy OF a work" is not "a kind of work").
6. **Questions** (`cover_cq/<CQ id>`, `cover`): for each question, the model gives its kind and path, and may add the
   minimal elements it needs. Code accepts the answer only if the question becomes covered, no covered question is
   lost and no structural error appears; otherwise it retries once with the reason. Elements added this way have
   `origin = "cq"`; a relation added without an example is flagged `NO_EXAMPLE`.
7. **Two languages** (`translate/<n>`, `review.translate`): each element gets its label in both languages; synonyms are
   sorted by language. Unlocked elements are updated directly.
8. **Duplicates** (`find_duplicates/*`): pairs of the same concept, also across languages, stored in `state.duplicates`.

Locked elements (categories, expert edits) are kept through any redraft; rejected ones are never re-added.

At the stop, the expert works through "À revoir" (duplicates, warnings, open questions) and the explorer:

- edits, adds, removes, merges any element (`apply` with typed edits);
- keeps two elements apart (`keep_apart`);
- sets a question's kind (`set_question_kind`);
- describes a change in words (`instruct`: preview of typed edits, nothing applied until confirmed);
- asks to complete open questions (`retry_gaps`), or to redraft.

Approving refuses structural errors and locks every element.

### 5.4 Trial and standard links (`propose_links` + `run_trial` → stop 4 `final_review`)

- **Standard links** (`reference.propose`): standard ontologies in `reference/` (Turtle, RDF/XML…) are loaded with their
  labels, kinds, domains and ranges; retired terms are skipped. For each element, candidates are ranked by wording and,
  when the provider offers embeddings, by meaning (reciprocal rank fusion). `link/<n>` asks the model to pick
  `equivalent`, `narrower` or none among the candidates; it cannot invent an IRI. `inference_warnings` says when
  accepting would imply something about the element's ends. Earlier decisions are kept.
- **Trial** (`trial.run`): `trial_extract/<chunk id>` (fast model) fills the model from each chunk, with the model sent in a
  compact form (`trial.compact`). Code loads entities and links, refusing anything the model does not allow (unknown
  class, attribute on the wrong class, value of the wrong type or outside the allowed list, link breaking its ends) and
  counting it in `violations`. Facts the model could not express go to `unmapped`; elements never used to `unused`.
  Each CQ is then answered on the trial graph (`trial.answer`): `answered` with sample rows, or `no_data` with why.

At the stop, the expert reads answers and samples, adds missing attributes found by the trial, decides links, edits the
model if needed (the trial must then run again before approving; `Project.stale`).

### 5.5 Last review (`run_final_check` → stop 5 `publish_review`)

1. `translate` again for elements still without a second-language label; a validated label in the wrong language
   becomes a proposed fix rather than a silent change.
2. `final_review/*` (`review.final_review`): the whole model in compact form (`review.outline`), the checks' findings and
   a trial summary. The model proposes corrections as typed edits, each with a problem type: `duplicate`,
   `specific_name`, `document_section`, `period_value`, `wrong_language`, `empty`, `wrong_link`, `other`.
3. Code adds the findings that need no judgement (named after a particular thing, unused category) if the model missed
   them, then keeps only fixes that apply one after the other, add no structural error and lose no covered question
   (`keep_valid`). If the answer is unusable, only the code's findings are proposed; the step does not fail.

At the stop, every fix is ticked; the expert unticks, then publishes: `approve(by, accepted)` applies the ticked fixes in
the expert's name (`apply_fixes`), exports, and records what was applied in the report.

## 6. Typed edits: the only way a model changes

`schema.Edit`: `op` (`add`, `update`, `remove`, `merge`), `kind`, `name` (for update/remove/merge), and the fields to set;
`None` means "unchanged", `parent = ""` clears a parent. The same class is the strict schema models answer with.

`edits.apply_edits(model, edits, actor, origin=None)` applies them one by one on a copy; a refused edit changes nothing
and is reported with a French message. Actor `"llm"` is a model; any other value is a person (or the last review acting
in the approver's name).

| Rule | Effect |
| --- | --- |
| Locked element | a model cannot update, remove or merge it, nor remove a class something locked depends on |
| Rejected label | a model cannot add it again; a person can (and it leaves the rejected list) |
| Unique class labels | adding or renaming to an existing class label is refused ("merge instead") |
| Same relation twice | same label between the same classes is refused |
| Attribute inherited | an attribute already on the class or a parent is refused |
| Ends must exist | a domain, range or parent must be a class (a label is accepted and resolved) |
| No cycles | a parent that would make a class its own ancestor is refused |
| Remove a class | its subclasses move up; relations and attributes using it are removed |
| Merge | everything pointing to the merged element is moved to the kept one; its labels become synonyms; quotes and allowed values are joined; identical relations/attributes that result are collapsed; question paths are renamed |
| Person's edit | the element becomes locked; a removal is remembered in `rejected` |

Local names come from the first label (`naming.local_name`: no accents, `SCREAMING_SNAKE`); a clash adds the owner class
or a number. Renaming a label never changes the name, so graphs already ingested stay valid.

## 7. Deterministic checks

`checks.lint(model)` returns issues (`error` blocks approval; `warning` and `info` inform):

| Code | Severity | Meaning |
| --- | --- | --- |
| `NAME_CLASH`, `DANGLING`, `CYCLE`, `NO_LABEL` | error | broken structure |
| `NO_DEFINITION` | warning | ingestion will have to guess |
| `UNSUPPORTED` | info | from the documents, but no quote found as written |
| `NO_EXAMPLE` | warning | relation added for a question with no example in the documents |
| `TWO_CONCEPTS` | warning | a class label joins two concepts |
| `NO_CATEGORY` | warning | a top class that is not a main category |
| `ISOLATED` | warning | no relation or attribute, own or inherited |
| `KIND_OR_LINK` | warning | both a kind of a class and linked to it |
| `SINGLE_CHILD` | info | only one subclass |
| `POSSIBLE_DUPLICATE`, `SAME_ENDS` | warning | see duplicates below |
| `SPECIFIC_NAME` | warning | the label contains an instance name or a code like "ESF V" |
| `EMPTY_CATEGORY` | warning | a category nothing uses |
| `POSSIBLE_INVERSE` | info | two relations in opposite directions |
| `REDUNDANT_RELATION` | warning | same relation repeated on a subclass |

`checks.duplicates(model, found)`: same wording, almost the same (character similarity ≥ 0.85), mostly the same words
(≥ 60 % shared), in both languages; attributes only on related classes; relations linking the same classes; plus pairs
found by a model. Pairs in `kept_apart` are left out.

`checks.coverage` / `check_cq`: a question is `covered` when its anchor exists, each step's relation connects to where
the previous step ended, and each attribute is on the path; the readable path and a Cypher skeleton are returned.
Questions are a test, never a scope: an element no question uses is not flagged.

## 8. What is published

`export.to_owl` writes RDF/XML, byte-identical for identical input:

- one namespace `config.namespace`, local names as above; classes, object properties, datatype properties;
- `rdfs:label` in the project language, plus one in the second language when different; `rdfs:comment` = definition;
  `skos:altLabel` for synonyms, each with its `xml:lang`. A synonym claimed by two classes is withheld (it would mistype
  mentions) and reported;
- `rdfs:subClassOf` for parents; `rdfs:domain` / `rdfs:range`, `xsd` ranges for attributes, `allowedValue` annotations for
  closed lists;
- accepted standard links: `owl:equivalentClass` or `rdfs:subClassOf` for classes, always `rdfs:subPropertyOf` for
  properties (production convention); standard IRIs are never subjects;
- annotations in `config.annotation_namespace`: `extractable` on everything, and for relations that serve a listing
  question, `isCatalogEnumerable` and `catalogDirection` (`forward` / `reverse`). Production retrieval matches labels
  exactly and gives nodes only their most specific label, so `export.catalog` writes the listed end as a union with its
  subclasses (one catalogue entry each) and reports what retrieval will still miss (`export.notes`).

`extraction_schema.json`: classes, relations, attributes with labels, translations, definitions, synonyms, ends.
`report.md`: approvals, each question (model coverage, trial answer, path), catalogue, last-review corrections, open
points, accepted links.

`tests/test_contract.py` loads the published file with copies of the production loaders (put them in `runtime/`, not
committed) and checks what they read.

## 9. Model access (`llm.py`)

Every call is `llm.complete(task, key, system, user, schema) -> schema instance`, with a Pydantic schema as strict
structured output. Implementations:

- `OpenAILLM`: any OpenAI-compatible endpoint (Groq, OpenAI) through `client.chat.completions.parse`, or Ollama's own API.
  - **cache**: `cache/<sha256(provider, model, schema, system, user)>.json`; a hit is logged "repris";
  - **model choice**: `FAST_TASKS` (`extract_terms`, `extract_facts`, `trial_extract`) use the fast model, all others
    the main one;
  - **budget**: with a tokens-per-minute limit (Groq: 8,000), the answer is capped at what the minute leaves, and a
    prompt too large to leave room is refused before sending;
  - **retries**: rate limits wait the time the provider asks (over 2 minutes means a daily quota: the step stops with a
    French message and can be run again later); malformed answers are retried, then retried on the main model with less
    reasoning; 413 and other errors are explained;
  - **embeddings** (OpenAI only) for standard-link search.
- `ReplayLLM`: canned answers from `examples/mediatheque/replay/<task>.json` (`key` → answer, `"*"` = default). Used by
  the demo and the tests.

Providers (`PROVIDERS`): `groq` (`openai/gpt-oss-120b`, fast `openai/gpt-oss-20b`, chunks of 5,000 characters, batches
of 25 lines, 1 worker), `openai`, `ollama` (local `qwen3:4b`). `ONTOLOGY_PROVIDER` picks one, else whichever key is set.
**To do:** a Google GenAI provider (INTEGRATION.md).

Prompts live next to the step that uses them (`EXTRACT`, `CONSOLIDATE`, `CATEGORIES`, `DRAFT_*`, `AUDIT`, `GROUP`,
`HIERARCHY`, `COVER`, `INSTRUCT`, `TRANSLATE`, `DUPLICATES`, `FINAL`, trial `PROMPT`, reference `PROMPT`). They are written
in English and ask for labels and reasons in the project language. Changing a prompt changes the cache key: the next run
pays again for that task.

## 10. Background jobs and logs

`tasks.py` (used by the API and the page):

- `enqueue(project, dir, step, label, work)`: one job at a time per project, recorded in `job.json` (`queued`, `running`,
  `done`, `failed`, with times and the error). With `ONTOGEN_TASKS_QUEUE` and `ONTOGEN_WORKER_URL` it creates a Cloud
  Tasks HTTP task to `POST /tasks/run` (deadline 30 minutes, the Cloud Tasks maximum; OIDC token when
  `ONTOGEN_TASKS_SERVICE_ACCOUNT` is set; `CLOUD_TASKS_EMULATOR_HOST` for the emulator); otherwise it runs a thread.
- `execute(dir, job_id, work)`: runs the step, records the outcome; a duplicate delivery of a finished job does nothing.
- Steps the API can start (`api.JOB_STEPS`): `vocabulary`, `categories`, `model`, `links`, `trial`, `gaps`, `final_check`.

`runlog.project_logger` writes `run.log` (and the terminal): step start/end, each model call (task, key, model, time,
tokens), waits and retries, never document text or keys. `GET /projects/{name}/job` returns the job and the last lines.

`jobs.py` is the older in-process runner used only by Streamlit.

## 11. REST API

`uvicorn ontogen.api:app`, interactive docs at `/docs`. Errors: 409 for a workflow rule (`WorkflowError`, `ParseError`,
a job already running), 502 for the model provider (`LLMError`), each with a French `detail`.

| Method and route | Purpose |
| --- | --- |
| `GET /projects` | summaries: name, title, stage, last update, job |
| `POST /projects` | create from `{title, language}` (name and namespace derived) |
| `POST /demo` | (re)create the demo |
| `GET /projects/{name}` | the view: state, coverage, issues, duplicates, publication notes, catalogue, stale, documents, job |
| `POST /projects/{name}/documents`, `DELETE …/documents/{file}` | add (multipart) or remove a document |
| `PUT /projects/{name}/questions` (`{text}`), `POST …/questions` (file) | set the questions |
| `POST /projects/{name}/jobs` (`{step}`), `GET …/job` | start a background step; its status and log |
| `POST /tasks/run` | worker called by Cloud Tasks |
| `POST /projects/{name}/run` | run up to the next stop inside the request (scripts, tests) |
| `PUT …/terms`, `POST …/terms/merge` | stop 1 |
| `PUT …/categories` | stop 2 |
| `POST …/edits`, `POST …/instruct`, `POST …/keep-apart`, `POST …/questions/{id}/kind`, `POST …/retry-gaps` | stop 3 (and 4) |
| `POST …/trial`, `POST …/links/{element}` | stop 4 |
| `POST …/approve` (`{by, accepted?}`), `POST …/reopen` (`{by, stage}`) | move between stops |
| `GET …/history` | every decision |
| `GET …/files`, `GET …/files/{file}`, `GET …/owl` | published files |
| `GET /help` | help texts and glossary |

## 12. The Angular page

`web/`: Angular 20.3.15, PrimeNG 20.4 (Lara preset in the brand colours, `core/theme.ts`), PrimeIcons 7, Graphology +
Sigma 3, Marked. Standalone components, lazy routes, signals. Everything on screen is French (`core/fr.ts` + the API's
French messages).

| Path | Role |
| --- | --- |
| `api/models.ts`, `api/api.service.ts` | the API's types and one method per route |
| `core/project.store.ts` | the open project: view, job polling (every 2 s while a job runs, refresh when it ends), actions with toasts, "approve then start the next step", label lookup in FR/EN |
| `core/user.service.ts` | the reviewer's name (to replace with the SSO user) |
| `core/fr.ts` | steps, stage names, kinds, datatypes, problem and check labels, dates |
| `pages/shell.page.ts` | header (name, FR/EN, help, glossary, history), step bar, "rouvrir" banner, job panel, routes |
| `pages/projects.page.ts` | list and "Nouvelle ontologie de domaine" |
| `pages/inputs.page.ts` | documents, questions, start |
| `pages/vocabulary.page.ts` | stop 1: filters (à vérifier / gardés / écartés), table, detail with quotes, merge |
| `pages/categories.page.ts` | stop 2: editable cards |
| `pages/model.page.ts` | stop 3: "À revoir" list with one-click actions, explorer, questions, bulk edit, instruction |
| `pages/trial.page.ts` | stop 4: figures, questions with answers, missing attributes (add in one click), refused facts by cause, data, model, standard links |
| `pages/final.page.ts` | stop 5: ticked corrections, publish |
| `pages/published.page.ts` | downloads and the report |
| `shared/explorer.component.ts` | class tree, class detail as sentences, attributes (own and inherited), relations with examples, sources, merge/remove |
| `shared/element-dialog.component.ts` | add or edit any element; sends one typed edit with only what changed |
| `shared/neighbour-graph.component.ts` | Sigma graph of a class and its neighbours |
| `shared/questions.component.ts` | each question: kind, path, trial answer, Cypher |
| `shared/job-panel.component.ts` | running step: progress from the log, log, retry on failure |

`environment.ts` / `environment.prod.ts`: API base URL and whether the demo button shows. `proxy.conf.json` sends `/api`
to `127.0.0.1:8000` in development.

## 13. Streamlit prototype and command line

`app.py` drives the same `Project` in-process: useful for quick checks; its own labels are English (the API's messages
are French). `ontogen` CLI: `demo`, `create`, `status`, `run` (to the next stop), `approve`, `reopen`.

## 14. Tests and the demo

`pytest` (82 tests):

| File | Covers |
| --- | --- |
| `tests/test_flow.py` | the whole workflow on the demo, edit rules, merges, checks, categories, class check, relations from facts, two languages, duplicates, last review, API, background jobs |
| `tests/test_io.py` | provider choice, cache, retries, quotas, budget, Ollama, parsing, chunking, logging, batching |
| `tests/test_app.py` | the Streamlit app driven through every stop |
| `tests/test_contract.py` | the OWL against copies of the production loaders; catalogue rules; standard ontology loading |

`web`: `npx ng test` (Karma, 4 tests on the store and step mapping).

The demo (`examples/mediatheque/`): three fictional documents, six questions, a mini standard ontology and canned
answers that include deliberate mistakes (a cycle, a duplicate class, a document section, a relation pointing the wrong
way, a fix that would lose a question) so each guard is exercised. **When you change a schema a step answers with, update
the matching replay file**, or the demo and tests fail with "pas de réponse enregistrée".

## 15. Configuration

`.env` (see `.env.example`):

| Variable | Use |
| --- | --- |
| `ONTOLOGY_PROVIDER` | `groq`, `openai`, `ollama` (to add: Google GenAI) |
| `GROQ_API_KEY`, `OPENAI_API_KEY` | provider keys |
| `ONTOLOGY_LLM_MODEL`, `ONTOLOGY_FAST_MODEL`, `ONTOLOGY_EMBEDDING_MODEL` | override the provider's models |
| `ONTOLOGY_TPM` | tokens per minute allowed by the plan |
| `ONTOLOGY_ANNOTATION_NAMESPACE` | namespace of the catalogue annotations read in production |
| `ONTOGEN_PROJECTS`, `ONTOGEN_REFERENCE`, `ONTOGEN_REPLAY` | folders; replay forces canned answers |
| `ONTOGEN_TASKS_QUEUE`, `ONTOGEN_WORKER_URL`, `ONTOGEN_TASKS_SERVICE_ACCOUNT`, `CLOUD_TASKS_EMULATOR_HOST` | background jobs |
| `OLLAMA_HOST`, `OLLAMA_NUM_CTX` | local models |

## 16. Known limits

- Quality has only been judged by eye; the full current flow has run on the demo, not yet on a real corpus.
- One parent per class; one catalogue direction per relation; listing by attribute only is not served by the catalogue.
- Trial entities are merged by name and class only; filters on a given name are ignored when answering questions.
- The trial reads the documents the model was built from: a held-out document would measure better.
- Tables are flattened by parsing, which loses which value belongs to which row.
- Local names keep their first wording.
- Storage is the local disk and the API trusts the `by` field: see INTEGRATION.md.
