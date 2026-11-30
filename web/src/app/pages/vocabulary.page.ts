import { Component, computed, effect, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ButtonModule } from 'primeng/button';
import { CheckboxModule } from 'primeng/checkbox';
import { InputTextModule } from 'primeng/inputtext';
import { SelectModule } from 'primeng/select';
import { SelectButtonModule } from 'primeng/selectbutton';
import { TableModule } from 'primeng/table';
import { TagModule } from 'primeng/tag';
import { TextareaModule } from 'primeng/textarea';
import { Api } from '../api/api.service';
import { Term, TermKind } from '../api/models';
import { KIND } from '../core/fr';
import { ProjectStore } from '../core/project.store';

type Filter = 'attention' | 'kept' | 'aside' | 'all';

/** Stop 1: the words of the domain. Terms needing attention first. */
@Component({
  selector: 'app-vocabulary',
  imports: [FormsModule, ButtonModule, CheckboxModule, InputTextModule, SelectModule, SelectButtonModule, TableModule, TagModule, TextareaModule],
  template: `
    @let editable = store.stage() === 'vocabulary_review';
    <section class="card stack">
      <div class="head">
        <div>
          <h2>Vocabulaire</h2>
          <p class="lead">{{ terms().length }} termes trouvés, {{ kept() }} gardés. Commencez par ceux à vérifier : le reste est en général juste.</p>
        </div>
        @if (editable) {
          <div class="row">
            <p-button label="Ajouter un terme" icon="pi pi-plus" severity="secondary" [outlined]="true" (onClick)="add()" />
            <p-button label="Enregistrer" [outlined]="true" [disabled]="!dirty()" (onClick)="save()" />
            <p-button label="Valider le vocabulaire" icon="pi pi-check" [disabled]="dirty() || store.running()"
                      (onClick)="store.approve('categories')" />
          </div>
        }
      </div>
      @if (dirty()) { <p class="small" style="color: var(--warn)">Modifications non enregistrées.</p> }
      <div class="row">
        <p-selectbutton [options]="filters()" [ngModel]="filter()" (ngModelChange)="filter.set($event); selected.set(null)" optionLabel="label" optionValue="value" [allowEmpty]="false" />
        <span class="spacer"></span>
        <input pInputText [ngModel]="search()" (ngModelChange)="search.set($event)" placeholder="Rechercher un terme" aria-label="Rechercher un terme" />
      </div>
      @if (missing().length) {
        <p class="small" style="color: var(--warn)">Aucun terme gardé n’est lié à : {{ missing().join(' · ') }}</p>
      }

      <div class="split">
        <p-table [value]="shown()" [paginator]="shown().length > 25" [rows]="25" dataKey="id" [rowHover]="true" styleClass="p-datatable-sm">
          <ng-template #header>
            <tr><th style="width:4rem">Garder</th><th>Terme</th><th>Nature</th><th>Pourquoi il est là</th><th>Source</th></tr>
          </ng-template>
          <ng-template #body let-t>
            <tr [class.selected-row]="selected()?.id === t.id" (click)="selected.set(t)" class="clickable">
              <td (click)="$event.stopPropagation()"><p-checkbox [binary]="true" [ngModel]="t.in_scope" (ngModelChange)="patch(t, { in_scope: $event })" [disabled]="!editable" [ariaLabel]="'Garder ' + t.label" /></td>
              <td><b>{{ t.label }}</b>@if (t.synonyms.length) { <div class="small muted">{{ t.synonyms.slice(0, 3).join(', ') }}</div> }</td>
              <td><p-tag [value]="kindLabel(t.kind)" [severity]="severity(t.kind)" /></td>
              <td class="small">{{ t.note || '—' }}</td>
              <td class="small">
                @if (t.origin === 'cq') { <p-tag severity="info" value="question seulement" />
                } @else if (t.origin === 'expert') { <span class="muted">vous</span>
                } @else if (verified(t)) { <span class="muted">{{ verified(t) }} citation(s)</span>
                } @else { <p-tag severity="danger" value="citation introuvable" /> }
              </td>
            </tr>
          </ng-template>
          <ng-template #emptymessage><tr><td colspan="5" class="muted">Rien ici.</td></tr></ng-template>
        </p-table>

        <aside class="card detail stack">
          @let t = selected();
          @if (t) {
            <div class="row"><h3>{{ t.label }}</h3><p-tag [value]="kindLabel(t.kind)" [severity]="severity(t.kind)" /></div>
            <label class="small muted" for="t-label">Libellé</label>
            <input pInputText id="t-label" [ngModel]="t.label" (ngModelChange)="patch(t, { label: $event })" [disabled]="!editable" />
            <label class="small muted" for="t-kind">Nature</label>
            <p-select inputId="t-kind" [options]="kinds" [ngModel]="t.kind" (ngModelChange)="patch(t, { kind: $event })" optionLabel="label" optionValue="value" [disabled]="!editable" />
            <label class="small muted" for="t-def">Définition</label>
            <textarea pTextarea id="t-def" rows="3" [ngModel]="t.definition" (ngModelChange)="patch(t, { definition: $event })" [disabled]="!editable"></textarea>
            <label class="small muted" for="t-syn">Synonymes (séparés par ;)</label>
            <input pInputText id="t-syn" [ngModel]="t.synonyms.join('; ')" (ngModelChange)="patch(t, { synonyms: split($event) })" [disabled]="!editable" />
            <h3>Sources</h3>
            @for (e of t.evidence; track $index) {
              <div class="quote" [class.unverified]="!e.verified">« {{ e.quote }} »
                <cite>{{ e.doc }}, p. {{ e.page }}@if (!e.verified) { — introuvable telle quelle dans le document : à vérifier }</cite></div>
            } @empty { <p class="small muted">Aucune citation.</p> }
            @if (t.cq_ids.length) {
              <h3>Questions qui l’utilisent</h3>
              @for (id of t.cq_ids; track id) { <p class="small"><b>{{ id }}</b> {{ question(id) }}</p> }
            }
            @if (editable) {
              <h3>Fusionner</h3>
              <p class="small muted">Si c’est la même chose qu’un autre terme : il devient son synonyme.</p>
              <div class="row">
                <p-select [options]="others()" [(ngModel)]="mergeInto" optionLabel="label" optionValue="id" [filter]="true" placeholder="Même chose que…" appendTo="body" />
                <p-button label="Fusionner" [outlined]="true" [disabled]="!mergeInto || dirty()" (onClick)="merge(t)" />
              </div>
              @if (dirty()) { <p class="small muted">Enregistrez d’abord vos modifications.</p> }
            }
          } @else {
            <p class="muted">Choisissez un terme pour voir ses sources et le modifier.</p>
          }
        </aside>
      </div>
    </section>
  `,
  styles: [`
    .split { display: grid; grid-template-columns: minmax(0, 1fr) 360px; gap: 16px; align-items: start; }
    @media (max-width: 1000px) { .split { grid-template-columns: 1fr; } }
    .detail { position: sticky; top: 12px; }
    .clickable { cursor: pointer; }
  `],
})
export class VocabularyPage {
  store = inject(ProjectStore);
  private api = inject(Api);
  kind = KIND;
  kinds = (Object.keys(KIND) as TermKind[]).map(k => ({ label: KIND[k], value: k }));
  terms = signal<Term[]>([]);
  filter = signal<Filter>('attention');
  search = signal('');
  selected = signal<Term | null>(null);
  mergeInto: string | null = null;

  private saved = computed(() => this.store.state()?.terms ?? []);
  dirty = computed(() => JSON.stringify(this.terms()) !== JSON.stringify(this.saved()));
  kept = computed(() => this.terms().filter(t => t.in_scope).length);
  attention = computed(() => this.terms().filter(t => t.in_scope && (t.origin === 'cq' || !this.verified(t) && t.origin !== 'expert' || !!t.note && /vérif|check/i.test(t.note))));
  filters = computed(() => [
    { label: `À vérifier (${this.attention().length})`, value: 'attention' },
    { label: `Gardés (${this.kept()})`, value: 'kept' },
    { label: `Écartés (${this.terms().length - this.kept()})`, value: 'aside' },
    { label: 'Tous', value: 'all' },
  ]);
  shown = computed(() => {
    const f = this.filter(), q = this.search().trim().toLowerCase();
    const base = f === 'attention' ? this.attention() : f === 'kept' ? this.terms().filter(t => t.in_scope)
      : f === 'aside' ? this.terms().filter(t => !t.in_scope) : this.terms();
    return q ? base.filter(t => [t.label, ...t.synonyms].some(s => s.toLowerCase().includes(q))) : base;
  });
  others = computed(() => this.terms().filter(t => t.id !== this.selected()?.id).map(t => ({ id: t.id, label: t.label })));
  missing = computed(() => {
    const asked = new Set(this.terms().filter(t => t.in_scope).flatMap(t => t.cq_ids));
    return (this.store.state()?.questions ?? []).filter(q => !asked.has(q.id)).map(q => q.id);
  });

  constructor() {
    effect(() => {
      this.terms.set(structuredClone(this.saved()));
      if (!this.attention().length && this.filter() === 'attention') this.filter.set('kept');
    });
  }

  kindLabel(k: TermKind): string { return KIND[k]; }
  verified(t: Term): number { return t.evidence.filter(e => e.verified).length; }
  severity(k: TermKind): 'info' | 'success' | 'warn' | 'secondary' {
    return ({ class: 'info', attribute: 'success', relation: 'warn', instance: 'secondary' } as const)[k];
  }
  split(v: string): string[] { return v.split(';').map(s => s.trim()).filter(Boolean); }
  question(id: string): string { return this.store.state()?.questions.find(q => q.id === id)?.text ?? ''; }

  patch(t: Term, change: Partial<Term>): void {
    const next = { ...t, ...change };
    this.terms.update(all => all.map(x => x.id === t.id ? next : x));
    if (this.selected()?.id === t.id) this.selected.set(next);
  }

  add(): void {
    const t: Term = { id: `X${Date.now()}`, label: 'Nouveau terme', kind: 'class', definition: '', synonyms: [], evidence: [],
      cq_ids: [], in_scope: true, note: '', origin: 'expert' };
    this.terms.update(all => [t, ...all]);
    this.filter.set('kept');
    this.selected.set(t);
  }

  save(): void { this.store.act(this.api.saveTerms(this.store.name(), this.terms(), this.store.me()), 'Vocabulaire enregistré'); }

  merge(t: Term): void {
    const target = this.terms().find(x => x.id === this.mergeInto);
    if (!target) return;
    this.store.act(this.api.mergeTerms(this.store.name(), t.id, target.id, this.store.me()),
      `« ${t.label} » est maintenant un synonyme de « ${target.label} »`, () => { this.selected.set(null); this.mergeInto = null; });
  }
}
