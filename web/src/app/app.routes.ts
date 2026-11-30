import { Routes } from '@angular/router';

export const routes: Routes = [
  { path: '', loadComponent: () => import('./pages/projects.page').then(m => m.ProjectsPage), title: 'Ontologies de domaine' },
  {
    path: 'ontologies/:name',
    loadComponent: () => import('./pages/shell.page').then(m => m.ShellPage),
    children: [
      { path: 'entrees', loadComponent: () => import('./pages/inputs.page').then(m => m.InputsPage), title: 'Entrées' },
      { path: 'vocabulaire', loadComponent: () => import('./pages/vocabulary.page').then(m => m.VocabularyPage), title: 'Vocabulaire' },
      { path: 'categories', loadComponent: () => import('./pages/categories.page').then(m => m.CategoriesPage), title: 'Catégories principales' },
      { path: 'modele', loadComponent: () => import('./pages/model.page').then(m => m.ModelPage), title: 'Modèle' },
      { path: 'essai', loadComponent: () => import('./pages/trial.page').then(m => m.TrialPage), title: 'Essai' },
      { path: 'verification', loadComponent: () => import('./pages/final.page').then(m => m.FinalPage), title: 'Vérification finale' },
      { path: 'publie', loadComponent: () => import('./pages/published.page').then(m => m.PublishedPage), title: 'Publié' },
    ],
  },
  { path: '**', redirectTo: '' },
];
