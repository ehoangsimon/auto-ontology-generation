// Every word shown on screen that does not come from the API. The interface is in French only.

import { CQKind, Datatype, ElementKind, Stage, TermKind } from '../api/models';

export interface StepDef { key: string; path: string; title: string; hint: string; stages: Stage[] }

/** The steps of the page, in order. `stages` are the backend stages shown by that step. */
export const STEPS: StepDef[] = [
  { key: 'setup', path: 'entrees', title: 'Entrées', hint: 'documents, questions', stages: ['setup'] },
  { key: 'vocabulary_review', path: 'vocabulaire', title: 'Vocabulaire', hint: 'étape 1', stages: ['vocabulary_review', 'categories'] },
  { key: 'categories_review', path: 'categories', title: 'Catégories principales', hint: 'étape 2', stages: ['categories_review', 'modeling'] },
  { key: 'model_review', path: 'modele', title: 'Modèle', hint: 'étape 3', stages: ['model_review', 'trial'] },
  { key: 'final_review', path: 'essai', title: 'Essai', hint: 'étape 4', stages: ['final_review', 'checking'] },
  { key: 'publish_review', path: 'verification', title: 'Vérification finale', hint: 'étape 5', stages: ['publish_review'] },
  { key: 'published', path: 'publie', title: 'Publié', hint: 'fichier OWL', stages: ['published'] },
];

export function stepOf(stage: Stage): number {
  return STEPS.findIndex(s => s.stages.includes(stage));
}

export const STAGE: Record<Stage, string> = {
  setup: 'Entrées', vocabulary_review: 'Vocabulaire', categories: 'Catégories en préparation',
  categories_review: 'Catégories principales', modeling: 'Modèle en préparation', model_review: 'Modèle',
  trial: 'Essai en préparation', final_review: 'Essai', checking: 'Vérification en préparation',
  publish_review: 'Vérification finale', published: 'Publié',
};

export const KIND: Record<TermKind, string> = { class: 'classe', relation: 'relation', attribute: 'attribut', instance: 'individu' };
export const KIND_PLURAL: Record<ElementKind, string> = { class: 'Classes', relation: 'Relations', attribute: 'Attributs' };

export const DATATYPE: Record<Datatype, string> = {
  string: 'texte', integer: 'nombre entier', decimal: 'nombre décimal', boolean: 'oui / non', date: 'date', dateTime: 'date et heure',
};

export const CQ_KIND: Record<CQKind, string> = {
  enumerate: 'une liste de choses', lookup: 'une valeur ou une chose', aggregate: 'un nombre ou un calcul', text_only: 'une explication, tirée du texte',
};

export const PROBLEM: Record<string, string> = {
  duplicate: 'Doublon', specific_name: 'Nommé d’après une chose particulière', document_section: 'Partie de document',
  period_value: 'Valeur qui change à chaque période', wrong_language: 'Mauvaise langue', empty: 'Inutilisé',
  wrong_link: 'Lien erroné', other: 'Autre',
};

export const ISSUE: Record<string, string> = {
  NAME_CLASH: 'Nom en double', DANGLING: 'Référence cassée', CYCLE: 'Cycle', NO_LABEL: 'Sans libellé',
  NO_DEFINITION: 'Sans définition', UNSUPPORTED: 'Sans citation', NO_EXAMPLE: 'Relation sans exemple',
  TWO_CONCEPTS: 'Deux notions dans un libellé', NO_CATEGORY: 'Hors catégorie', ISOLATED: 'Isolée',
  KIND_OR_LINK: 'Sorte de, ou reliée ?', SINGLE_CHILD: 'Une seule sous-classe', POSSIBLE_DUPLICATE: 'Doublon possible',
  SAME_ENDS: 'Mêmes extrémités', SPECIFIC_NAME: 'Chose particulière', EMPTY_CATEGORY: 'Catégorie inutilisée',
  POSSIBLE_INVERSE: 'Relation inverse', REDUNDANT_RELATION: 'Relation redondante',
};

export const JOB_STEP_LABEL: Record<string, string> = {
  vocabulary: 'Lecture des documents', categories: 'Proposition des catégories principales', model: 'Rédaction du modèle',
  links: 'Recherche de termes standard', trial: 'Essai sur vos documents', gaps: 'Questions ouvertes',
  final_check: 'Dernière vérification avant publication',
};

export const LANG: Record<string, string> = { fr: 'français', en: 'anglais' };

export function date(iso: string): string {
  if (!iso) return '';
  const d = new Date(iso);
  const today = new Date();
  return d.toDateString() === today.toDateString()
    ? `aujourd’hui à ${d.toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' })}`
    : d.toLocaleDateString('fr-FR', { day: 'numeric', month: 'short', year: 'numeric' });
}
