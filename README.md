# Ontology workshop

Builds a domain ontology from a few documents and a list of competency questions, with a domain
expert deciding at five stops. The expert only reviews proposals and approves: each approval starts the next
step. The output is one OWL file for knowledge-graph ingestion.

```
documents + questions
   │  extract terms per chunk, consolidate
   ▼
■ STOP 1  Vocabulary          keep / reword / merge / add terms, with source quotes
   │  8–15 main categories proposed from the vocabulary and the questions
   ▼
■ STOP 2  Main categories     keep / reword / add; every detailed class will sit under one
   │  classes under the categories → class check (value? role? section? duplicate?) → attributes
   │  → relations from links found between named things in the documents → hierarchy → one pass per question
   │  → labels in both languages → possible duplicates
   ▼
■ STOP 3  Model               graph, editable tables, question coverage, checks, "ask for a change"
   │  trial ingestion on the same documents + candidate links to standard ontologies
   ▼
■ STOP 4  Trial & standards   what the model cannot express, which questions return data, accept links
   │  last review: missing translations, then corrections for what slipped through (duplicates,
   │  names of particular things, report sections, period values, unused categories), each checked by code
   ▼
■ STOP 5  Final check         corrections are ticked by default: untick, then publish
   ▼
<prefix>.owl · extraction_schema.json · report.md
```

Labels are written in the project language and in a second one (English for a French project, `second_language`
in the config), each with its `xml:lang` tag: `rdfs:label` for the label, `skos:altLabel` for synonyms.

## Documentation

- [docs/GUIDE.md](docs/GUIDE.md): how everything works, module by module and step by step (start here).
- [docs/INTEGRATION.md](docs/INTEGRATION.md): what remains to bring it into Almia Knowledge, and the questions to settle.
- [docs/DESIGN.md](docs/DESIGN.md): why it differs from the earlier pipeline; production points to confirm.
- [web/README.md](web/README.md): the Angular page.

Orchestration is a stage machine in the project's state (no LangGraph): see GUIDE.md, section 3.

## Interfaces

- `web/`: the production page (Angular 20, PrimeNG, in French), over the REST API `ontogen/api.py`.
- `app.py`: the Streamlit prototype, kept for quick local checks.
- `ontogen` command line: `demo`, `create`, `status`, `run`, `approve`, `reopen`.

## Run it locally

```bash
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
```

API (from the project folder):

```bash
.venv/bin/uvicorn ontogen.api:app --host 127.0.0.1 --port 8000
```

Page (Node 20.19+ or 22; in a second terminal):

```bash
cd web && npm install && PATH=/opt/homebrew/opt/node@22/bin:$PATH npx ng serve
```

Open http://localhost:4200 and click **Charger la démo**: a fictional media library whose model answers are canned,
some wrong on purpose, so the whole flow runs without an API key.

## Use it on your domain

1. Copy `.env.example` to `.env`; set the provider key (`GROQ_API_KEY` or `OPENAI_API_KEY` today; Google GenAI is item 2
   of INTEGRATION.md) and `ONTOLOGY_ANNOTATION_NAMESPACE` to the namespace the production loaders read.
2. Optional: put base ontologies and overlays in `reference/` for standard links.
3. In the page: **Nouvelle ontologie de domaine**, add documents (PDF, DOCX, TXT, MD) and questions, then follow the steps.

Document text is sent to the model provider. On Groq's free tier (8,000 tokens per minute, a daily quota), a step can stop
on the quota: run it again later, finished answers are kept. `input/`, `projects/`, `reference/` and `runtime/` stay out
of git.

## Tests

```bash
.venv/bin/pytest
```

```bash
cd web && CHROME_BIN="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" npx ng test --watch=false --browsers=ChromeHeadless
```
