// Types of the ontology API (ontogen/api.py). Field names follow the backend exactly.

export type Stage =
  | 'setup' | 'vocabulary_review' | 'categories' | 'categories_review' | 'modeling' | 'model_review'
  | 'trial' | 'final_review' | 'checking' | 'publish_review' | 'published';
export type ElementKind = 'class' | 'relation' | 'attribute';
export type TermKind = ElementKind | 'instance';
export type Datatype = 'string' | 'integer' | 'decimal' | 'boolean' | 'date' | 'dateTime';
export type CQKind = 'lookup' | 'enumerate' | 'aggregate' | 'text_only';
export type Origin = 'document' | 'cq' | 'llm' | 'expert' | 'category';

export interface Evidence { doc: string; page: number; quote: string; verified: boolean }

export interface Term {
  id: string; label: string; kind: TermKind; definition: string; synonyms: string[];
  evidence: Evidence[]; cq_ids: string[]; in_scope: boolean; note: string; origin: 'document' | 'cq' | 'expert';
}

export interface Element {
  name: string; label: string; definition: string; synonyms: string[];
  translation: string; translation_synonyms: string[]; evidence: Evidence[];
  origin: Origin; locked: boolean; rationale: string;
}
export interface OntClass extends Element { parent: string | null }
export interface Relation extends Element { domain: string; range: string }
export interface Attribute extends Element { domain: string; datatype: Datatype; allowed_values: string[] }

export interface Step { relation: string; direction: 'out' | 'in' }
export interface CQ {
  id: string; text: string; kind: CQKind; kind_set: boolean; anchor: string | null;
  steps: Step[]; attributes: string[]; mapped: boolean; note: string;
}

export interface OntologyModel {
  classes: OntClass[]; relations: Relation[]; attributes: Attribute[]; cqs: CQ[];
  rejected: { kind: ElementKind; label: string; reason: string }[];
  examples: string[]; kept_apart: string[];
}

export interface Category { label: string; definition: string; synonyms: string[]; examples: string[]; keep: boolean }

export interface Edit {
  op: 'add' | 'update' | 'remove' | 'merge'; kind: ElementKind; name: string | null; label: string | null;
  definition: string | null; synonyms: string[] | null; translation: string | null; translation_synonyms: string[] | null;
  parent: string | null; domain: string | null; range: string | null; datatype: Datatype | null;
  allowed_values: string[] | null; merge_into: string | null; rationale: string;
}
export interface EditResult { edit: Edit; applied: boolean; message: string; name: string }

export interface Issue { severity: 'error' | 'warning' | 'info'; code: string; element: string; message: string }
export interface Coverage { cq_id: string; status: 'covered' | 'gap' | 'text_only'; reason: string; path: string; cypher: string }
export interface Duplicate { kind: ElementKind; a: string; b: string; reason: string }
export interface Fix { problem: string; edit: Edit; reason: string; accepted: boolean }

export interface Link {
  element: string; iri: string; ref_label: string; ref_definition: string; relation: 'equivalent' | 'narrower';
  rationale: string; warnings: string[]; decision: 'pending' | 'accepted' | 'refused';
}

export interface Fact { id: string; cls: string; name: string; attributes: Record<string, string>; evidence: Evidence[] }
export interface Trial {
  nodes: Fact[]; edges: { source: string; relation: string; target: string }[]; violations: string[];
  unmapped: { statement: string; reason: string; doc: string }[]; unused: string[];
  answers: { cq_id: string; status: 'answered' | 'no_data' | 'gap' | 'text_only'; rows: number; sample: string[]; reason: string }[];
}

export interface Config {
  title: string; namespace: string; prefix: string; language: string; second_language: string; annotation_namespace: string;
}

export interface State {
  config: Config; stage: Stage; questions: CQ[]; chunks: { id: string; doc: string; page: number; text: string }[];
  terms: Term[]; model: OntologyModel; categories: Category[]; unmodelled: string[]; model_notes: string[];
  links: Link[]; trial: Trial | null; trial_signature: string; duplicates: Duplicate[]; fixes: Fix[];
  final_notes: string[]; revision: number; approvals: Record<string, string>;
}

export interface Job {
  id: string; step: string; label: string; status: 'queued' | 'running' | 'done' | 'failed';
  queued_at: string; started_at: string; finished_at: string; error: string;
}

export interface View {
  name: string; state: State; coverage: Coverage[]; issues: Issue[]; duplicates: Duplicate[]; notes: string[];
  catalog: { subject: string; relation: string; target: string; direction: string; cqs: string[] }[];
  stale: boolean; documents: string[]; job: Job | null;
}

export interface Summary { name: string; title: string; stage: Stage; updated: string; job: Job | null }
export interface JobView { job: Job | null; log: string[] }
export interface Help { glossary: Record<string, string>; pages: Record<string, { title: string; purpose: string; do: string; impact: string }> }

export type JobStep = 'vocabulary' | 'categories' | 'model' | 'links' | 'trial' | 'gaps' | 'final_check';

export function emptyEdit(op: Edit['op'], kind: ElementKind, fields: Partial<Edit> = {}): Edit {
  return {
    op, kind, name: null, label: null, definition: null, synonyms: null, translation: null, translation_synonyms: null,
    parent: null, domain: null, range: null, datatype: null, allowed_values: null, merge_into: null, rationale: '', ...fields,
  };
}
