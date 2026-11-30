import { Component, computed, effect, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ConfirmationService } from 'primeng/api';
import { ButtonModule } from 'primeng/button';
import { InputTextModule } from 'primeng/inputtext';
import { TextareaModule } from 'primeng/textarea';
import { ToggleSwitchModule } from 'primeng/toggleswitch';
import { Api } from '../api/api.service';
import { Category } from '../api/models';
import { ProjectStore } from '../core/project.store';

/** Stop 2: the 8 to 15 main categories every class will sit under. */
@Component({
  selector: 'app-categories',
  imports: [FormsModule, ButtonModule, InputTextModule, TextareaModule, ToggleSwitchModule],
  template: `
    @let editable = store.stage() === 'categories_review';
    <section class="card stack">
      <div class="head">
        <div>
          <h2>Catégories principales</h2>
          <p class="lead">Les grandes sortes de choses de votre domaine. Chaque classe détaillée se rangera sous l’une d’elles.
            Désactivez ce qui n’en est pas une (une valeur, un rôle, une partie de rapport), renommez, ajoutez ce qui manque.</p>
        </div>
        @if (editable) {
          <div class="row">
            <p-button label="Ajouter une catégorie" icon="pi pi-plus" severity="secondary" [outlined]="true" (onClick)="add()" />
            <p-button label="Enregistrer" [outlined]="true" [disabled]="!dirty()" (onClick)="save()" />
            <p-button [label]="'Valider ' + active() + ' catégories'" icon="pi pi-check" [disabled]="dirty() || !active() || store.running()" (onClick)="store.approve('model')" />
          </div>
        }
      </div>
      @if (dirty()) { <p class="small" style="color: var(--warn)">Modifications non enregistrées.</p> }
      @if (!cats().length) {
        <p class="muted">Aucune catégorie pour l’instant.</p>
        @if (editable || store.stage() === 'categories') { <div><p-button label="Proposer les catégories" (onClick)="store.start('categories')" [disabled]="store.running()" /></div> }
      }
      <div class="cards">
        @for (c of cats(); track $index; let i = $index) {
          <article class="cat" [class.off]="!c.keep">
            <div class="row nowrap">
              <input pInputText class="name" [ngModel]="c.label" (ngModelChange)="patch(i, { label: $event })" [disabled]="!editable" [attr.aria-label]="'Nom de la catégorie ' + (i + 1)" />
              <p-toggleswitch [ngModel]="c.keep" (ngModelChange)="patch(i, { keep: $event })" [disabled]="!editable" [ariaLabel]="'Garder ' + c.label" />
            </div>
            <label class="small muted" [for]="'syn' + i">Aussi appelée (séparés par ;)</label>
            <input pInputText [id]="'syn' + i" [ngModel]="c.synonyms.join('; ')" (ngModelChange)="patch(i, { synonyms: split($event) })" [disabled]="!editable" />
            <label class="small muted" [for]="'def' + i">Ce que c’est</label>
            <textarea pTextarea [id]="'def' + i" rows="2" [ngModel]="c.definition" (ngModelChange)="patch(i, { definition: $event })" [disabled]="!editable"></textarea>
            <p class="small muted">Couvre : {{ c.examples.join(', ') || '—' }}</p>
          </article>
        }
      </div>
      @if (unplaced().length) {
        <details>
          <summary>{{ unplaced().length }} classe(s) du vocabulaire n’entrent dans aucune catégorie</summary>
          <p class="small">{{ unplaced().join(' · ') }} — ajoutez une catégorie, ou laissez-les : elles seront rangées au mieux.</p>
        </details>
      }
      @if (editable) {
        <div><p-button label="Proposer à nouveau" icon="pi pi-refresh" severity="secondary" [text]="true" (onClick)="again()" /></div>
      }
    </section>
  `,
  styles: [`
    .cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr)); gap: 12px; }
    .cat { border: 1px solid var(--line); border-radius: var(--radius); padding: 12px; display: grid; gap: 6px; background: var(--card); }
    .cat.off { opacity: .55; }
    .nowrap { flex-wrap: nowrap; }
    .name { font-weight: 650; color: var(--brand-brown); flex: 1; min-width: 0; }
  `],
})
export class CategoriesPage {
  store = inject(ProjectStore);
  private api = inject(Api);
  private confirm = inject(ConfirmationService);
  cats = signal<Category[]>([]);
  private saved = computed(() => this.store.state()?.categories ?? []);
  dirty = computed(() => JSON.stringify(this.cats()) !== JSON.stringify(this.saved()));
  active = computed(() => this.cats().filter(c => c.keep).length);
  unplaced = computed(() => {
    const covered = new Set(this.cats().flatMap(c => c.examples.map(e => e.toLowerCase())));
    return (this.store.state()?.terms ?? []).filter(t => t.in_scope && t.kind === 'class' && !covered.has(t.label.toLowerCase())
      && !this.cats().some(c => c.label.toLowerCase() === t.label.toLowerCase())).map(t => t.label);
  });

  constructor() { effect(() => this.cats.set(structuredClone(this.saved()))); }

  split(v: string): string[] { return v.split(';').map(s => s.trim()).filter(Boolean); }
  patch(i: number, change: Partial<Category>): void { this.cats.update(all => all.map((c, j) => j === i ? { ...c, ...change } : c)); }
  add(): void { this.cats.update(all => [...all, { label: 'Nouvelle catégorie', definition: '', synonyms: [], examples: [], keep: true }]); }
  save(): void { this.store.act(this.api.saveCategories(this.store.name(), this.cats(), this.store.me()), 'Catégories enregistrées'); }

  again(): void {
    this.confirm.confirm({
      header: 'Proposer à nouveau ?', message: 'Une nouvelle proposition remplace cette liste, y compris vos modifications.',
      acceptLabel: 'Proposer', rejectLabel: 'Annuler', accept: () => this.store.start('categories'),
    });
  }
}
