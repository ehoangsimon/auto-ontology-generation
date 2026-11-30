import { definePreset } from '@primeuix/themes';
import Lara from '@primeuix/themes/lara';

/**
 * Lara, the theme of the existing interface, in the brand colours: the blue of the website for actions,
 * a very light grey for surfaces. The brown of the logo is used for titles (see styles.scss).
 */
export const Brand = definePreset(Lara, {
  semantic: {
    primary: {
      50: '#eef4ff', 100: '#d9e5ff', 200: '#b3cbff', 300: '#80a8ff', 400: '#4d85ff', 500: '#0052ff',
      600: '#0047de', 700: '#003bb8', 800: '#002f91', 900: '#00246e', 950: '#00164a',
    },
    colorScheme: {
      light: {
        surface: {
          0: '#ffffff', 50: '#f7f7f8', 100: '#f0f0f2', 200: '#e3e3e7', 300: '#cfcfd5', 400: '#a9a9b2',
          500: '#82828c', 600: '#62626b', 700: '#4a4a52', 800: '#34343a', 900: '#222226', 950: '#141416',
        },
      },
    },
  },
});

/** French texts of PrimeNG's own components (dialogs, file upload, filters). */
export const PRIMENG_FR = {
  accept: 'Oui', reject: 'Non', cancel: 'Annuler', choose: 'Choisir', upload: 'Envoyer', clear: 'Effacer',
  apply: 'Appliquer', addRule: 'Ajouter une règle', removeRule: 'Retirer la règle', matchAll: 'Toutes les règles',
  matchAny: 'Au moins une règle', startsWith: 'Commence par', contains: 'Contient', notContains: 'Ne contient pas',
  endsWith: 'Se termine par', equals: 'Égal à', notEquals: 'Différent de', noFilter: 'Aucun filtre',
  emptyMessage: 'Aucun résultat', emptyFilterMessage: 'Aucun résultat', emptySearchMessage: 'Aucun résultat',
  selectionMessage: '{0} élément(s) sélectionné(s)', pending: 'En attente', fileSizeTypes: ['o', 'Ko', 'Mo', 'Go', 'To'],
  aria: { close: 'Fermer', previous: 'Précédent', next: 'Suivant', navigation: 'Navigation' },
};
