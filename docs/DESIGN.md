# Design: what changed from the existing pipeline, and why

## Kept

| Principle | Where |
| --- | --- |
| Models propose, deterministic code decides | `edits.py`, `checks.py` |
| Reference ontologies are read-only, never a triple subject | `export.py` |
| One `#` namespace, SCREAMING_SNAKE names, `extractable` / catalogue annotations | `export.py` |
| `ADOPT` property → `subPropertyOf`, never `equivalentProperty` | `export.py` |
| Ambiguous aliases are withheld | `export.aliases` |
| Questions see the canonical vocabulary and may add to it | `modeling.cover` |
| An expert's decision is never silently undone | `locked` and `rejected` |
| Source quotes; they are checked against the text | `vocabulary.verify` |

## Changed

| Before | Now | Why |
| --- | --- | --- |
| 11 stages, 2 review points (one only on failure) | 5 model steps, 5 systematic stops (vocabulary, main categories, model, trial, final check) | the expert is cheapest to involve before structure exists |
| Draft → canonical requirements → alignment → façade, each with its own ids | one model, stable names | most of the hashing existed to keep these copies in sync |
| Hash pins across artefacts, fingerprint-bound decisions | one revisioned `state.json`, `locked` elements, `history.jsonl` | same guarantee (nothing the expert settled changes silently) with one mechanism |
| LangGraph + SQLite checkpoint | a stage field | the flow is linear with three waits |
| Paid stages never retried | every model answer cached by content | a failed run resumes and pays only for what is missing |
| Pairwise duplicate judgement, then component repair | exact grouping + one consolidation call; leftovers shown, not dropped | no contradictory pairs to repair at three-document scale |
| Bundle → alignment ×3 passes → skeleton, before modelling | candidate links after modelling, each accepted by the expert | earlier runs mapped to `org:linkedTo` and `vcard:Group`; a link can no longer shape the model |
| Skeleton materialised | dropped | only its IRIs were needed, and the runtime does not follow `subPropertyOf` |
| HermiT | structural checks | see below |
| Coverage = structure only | structure, then a trial ingestion | coverage does not show that a question can be answered |
| Excel workbook | UI over an API | same operations from Angular later |
| Individuals in the ontology | left to ingestion; closed lists become `allowedValue` | instances are graph data, not schema |

**HermiT.** The generated ontology has no disjointness, negation or cardinality, so on its own it cannot
be inconsistent or have an unsatisfiable class; the reasoner could only react to axioms of an imported
reference. What does go wrong (cycles, dangling ends, duplicate names, unintended inference from a
linked property) is checked directly. Bring a reasoner back if disjointness axioms are added.

## Ideas taken from elsewhere

- **EvoOntology** (Renmin University, [paper](https://arxiv.org/abs/2609.15779), [code](https://github.com/ruc-datalab/EvoOntology)):
  typed edits, accepted only when a paired before/after check passes, driven by attributed failures. Here: a question
  may extend the model only if its own gap closes and no other question or check gets worse; the trial separates
  "the model cannot express this" from "the documents do not say it". Note that it targets data agents, not OWL.
- **NVIDIA Auto Ontology** ([code](https://github.com/NVIDIA/auto-ontology)): generate → certify → test, with certification
  per element that survives regeneration. It ingests databases rather than documents.
- **CQ4OE** ([paper](https://arxiv.org/abs/2609.26029)): models recover vocabulary far better than hierarchy and properties.
  Hence vocabulary first, and a separate hierarchy pass.
- **Memoryless CQbyCQ / Ontogenia** ([paper](https://arxiv.org/abs/2503.05388)): question-by-question modelling covers more but adds
  superfluous elements, and multiple domains/ranges are the most common flaw. Hence one shared draft, then question-by-question
  gap filling; one domain and one range by construction; `UNSUPPORTED` check (no verified quote); not being used by a question is never flagged, since questions test the model rather than bound it.

- **Semantica** ([code](https://github.com/semantica-agi/semantica)) and **EDC**, extract–define–canonicalize: the schema follows
  from facts extracted first. Here: relations come only from links found between named things in the documents, grouped
  by phrase; code widens their ends until every example fits and refuses a relation without one. Relations added for a
  question without any example are flagged (`NO_EXAMPLE`).
- **Middle-out modelling and OntoClean-style checks**: a few broad categories first, approved by the expert, then detail
  under them (`NO_CATEGORY` otherwise); each drafted class is checked for being a value (→ attribute), a role or state
  (→ relation), a document section (→ removed) or a duplicate (→ merged). Changes are listed for the expert.

- **Last review before publishing**: experts approve what they are shown, so a final model pass looks for what
  would mislead ingestion (duplicates across languages, names of particular things, report sections, values that
  change every period, unused categories). It proposes typed edits only; code keeps those that apply, add no error
  and lose no question, and the expert publishes with all of them ticked by default.

## To confirm before connecting to production

The published OWL is checked against the real `catalog_schema_loader` and `extraction_schema_loader` (`tests/test_contract.py`, when
copies are in `runtime/`, which is not committed). Retrieval behaviour below was reported from the code by Copilot, not read here.

1. **Superclass questions.** Nodes carry only their most specific label and the catalogue matches labels exactly, so listing
   "ouvrages" misses `LIVRE` nodes. The export declares unions (same meaning), so each subclass can be listed by name, but the general
   question still fails. Fix in production: write ancestor labels at ingestion, or expand subclasses in the catalogue query.
2. **First match wins.** `matching[0]` means two relations listing the same class compete, in no fixed order. Reported to the expert.
   Fix in production: also match the anchor class.
3. **One relation per catalogue entry.** Two-relation questions are left to the two-hop tool and reported.
4. **`extractable`** is read by neither loader. Kept because the READMEs mention it; confirm or drop.
5. **Closed lists.** `allowedValue` is new; confirm other loaders ignore unknown annotations.
6. **Same-named attributes** on unrelated classes become `CLASS_ATTRIBUTE`, to avoid two domains.

## Known limits

- A relation has one catalogue direction. When questions need both, the most frequent wins and the others are reported.
- A question that lists things by attribute only (no relation) cannot be served by the catalogue; it is reported.

- Live runs so far: three fictional one-page documents on Groq `gpt-oss`. Quality on a real corpus is unmeasured.
- Groq lists no embedding models, so links to standards are found by wording only (OpenAI adds semantic search).
- "Answered" means the path returns data, not that the answer is correct; filters on a name are ignored.
- The trial uses the documents the model was built from. Use held-out documents for a fair measure.
- Consolidation is one call: fine for a few documents, needs batching for dozens.
- Trial entities merge by name and class only.
- Both production loaders read local names only, never labels, so a second `rdfs:label` changes nothing for them.
  Local names stay those of the first wording (a class first drafted as "Quarterly Report" keeps `QUARTERLY_REPORT`).
- Single parent per class. No authentication yet; storage is the local disk (GCS is item 3 of INTEGRATION.md).

## Next

1. Run on a real corpus; keep the expert's edits: accepted, edited and refused proposals are the gold set the old pipeline lacked.
2. Turn recurring `unmapped` facts into proposed edits at stop 3. (Integration work: see INTEGRATION.md.)
3. Hold out one document for the trial.
4. Feed production ingestion failures back as the same typed edits.
