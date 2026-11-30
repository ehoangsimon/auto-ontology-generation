import { Component, computed, effect, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ButtonModule } from 'primeng/button';
import { CheckboxModule } from 'primeng/checkbox';
import { InputTextModule } from 'primeng/inputtext';
import { SelectButtonModule } from 'primeng/selectbutton';
import { TableModule } from 'primeng/table';
import { TabsModule } from 'primeng/tabs';
import { TagModule } from 'primeng/tag';
import { TextareaModule } from 'primeng/textarea';
import { Api } from '../api/api.service';
import { Edit, EditResult, ElementKind, emptyEdit } from '../api/models';
import { ISSUE, KIND_PLURAL } from '../core/fr';
import { ProjectStore } from '../core/project.store';
import { ElementDialogComponent, ElementDraft } from '../shared/element-dialog.component';
import { ExplorerComponent } from '../shared/explorer.component';
import { QuestionsComponent } from '../shared/questions.component';

interface Item {
  key: string; kind: 'dup' | 'warn' | 'error' | 'question'; title: string; text: string; why: string;
  a?: string; b?: string; elementKind?: ElementKind; element?: string; fix?: 'remove' | 'open' | 'gaps';
}

/** Stop 3: the proposed model. The review list first, then the explorer. */
@Component({
  selector: 'app-model',
  imports: [FormsModule, ButtonModule, CheckboxModule, InputTextModule, SelectButtonModule, TableModule, TabsModule, TagModule, TextareaModule,
    ExplorerComponent, QuestionsComponent, ElementDialogComponent],
  template: `
    @let m = store.model()!;
    <section class="card stack">
      <div class="head">
        <div>
          <h2>Modèle</h2>
          <p class="lead">{{ m.classes.length }} classes, {{ m.relations.length }} relations, {{ m.attributes.length }} attributs.
            Videz d’abord la liste « À revoir », puis lisez chaque classe comme des phrases : chacune doit toujours être vraie.</p>
        </div>
        @if (editable()) {
          <div class="row">
            <p-button label="Rédiger à nouveau" icon="pi pi-refresh" severity="secondary" [text]="true" (onClick)="store.start('model')" [disabled]="store.running()" />
            <p-button label="Valider le modèle" icon="pi pi-check" [disabled]="store.running() || errors() > 0" (onClick)="store.approve('trial')" />
          </div>
        }
      </div>
      @if (errors()) { <p class="small" style="color: var(--bad)">{{ errors() }} erreur(s) de structure à corriger avant de valider.</p> }

      <div class="row"><h3>À revoir</h3><p-tag [value]="'' + items().length" [severity]="items().length ? 'warn' : 'success'" />
        <span class="spacer"></span>
        @if (items().length > limit()) { <p-button [label]="'Voir les ' + items().length" size="small" [text]="true" (onClick)="limit.set(999)" /> }
      </div>
      <div class="inbox">
        @for (it of items().slice(0, limit()); track it.key) {
          <div class="inbox-item" [class.dup]="it.kind === 'dup'" [class.question]="it.kind === 'question'" [class.error]="it.kind === 'error'">
            <span class="stripe"></span>
            <div><b>{{ it.title }} :</b> {{ it.text }}<div class="why">{{ it.why }}</div></div>
            <div class="row">
              @if (editable()) {
                @if (it.kind === 'dup') {
                  <p-button [label]="'Garder ' + store.nameOf(it.a!)" size="small" [outlined]="true" (onClick)="keep(it, it.a!, it.b!)" />
                  <p-button [label]="'Garder ' + store.nameOf(it.b!)" size="small" [outlined]="true" (onClick)="keep(it, it.b!, it.a!)" />
                  <p-button label="Différents" size="small" [text]="true" (onClick)="apart(it)" />
                } @else if (it.fix === 'remove') {
                  <p-button label="Supprimer" size="small" severity="danger" [outlined]="true" (onClick)="remove(it)" />
                  <p-button label="Ouvrir" size="small" [text]="true" (onClick)="open(it)" />
                } @else if (it.fix === 'gaps') {
                  <p-button label="Compléter" size="small" [outlined]="true" [disabled]="store.running()" (onClick)="store.start('gaps')" />
                } @else {
                  <p-button label="Ouvrir" size="small" [outlined]="true" (onClick)="open(it)" />
                }
                @if (it.kind !== 'error') { <p-button label="Ignorer" size="small" [text]="true" severity="secondary" (onClick)="dismiss(it)" /> }
              } @else {
                <p-button label="Ouvrir" size="small" [text]="true" (onClick)="open(it)" />
              }
            </div>
          </div>
        } @empty { <p class="muted">Rien à revoir.</p> }
      </div>

      @if (store.state()!.model_notes.length || store.state()!.unmodelled.length || store.view()!.notes.length) {
        <div class="stack">
          @if (store.state()!.model_notes.length) {
            <details><summary>Ce que les contrôles automatiques ont changé ({{ store.state()!.model_notes.length }})</summary>
              <ul class="small">@for (n of store.state()!.model_notes; track $index) { <li>{{ n }}</li> }</ul></details>
          }
          @if (store.state()!.unmodelled.length) {
            <details><summary>Termes validés que le modèle n’utilise pas ({{ store.state()!.unmodelled.length }})</summary>
              <p class="small">{{ store.state()!.unmodelled.join(' · ') }}</p></details>
          }
          @if (store.view()!.notes.length) {
            <details><summary>Comment le modèle sera publié ({{ store.view()!.notes.length }} remarque(s))</summary>
              <ul class="small">@for (n of store.view()!.notes; track $index) { <li>{{ n }}</li> }</ul></details>
          }
        </div>
      }
    </section>

    <p-tabs [value]="tab()" (valueChange)="tab.set($any($event))">
      <p-tablist>
        <p-tab value="explorer">Explorateur</p-tab>
        <p-tab value="questions">Questions <p-tag [value]="questionsLabel()" severity="secondary" /></p-tab>
        <p-tab value="bulk">Modifier en masse</p-tab>
        @if (editable()) { <p-tab value="ask">Demander une modification</p-tab> }
      </p-tablist>
      <p-tabpanels>
        <p-tabpanel value="explorer"><app-explorer [editable]="editable()" [(selected)]="selected" /></p-tabpanel>
        <p-tabpanel value="questions"><app-questions [editable]="editable()" /></p-tabpanel>
        <p-tabpanel value="bulk">
          <section class="card stack">
            <p class="small muted">Tous les éléments dans un tableau, pour les changements nombreux. Rien n’est enregistré avant « Enregistrer ».</p>
            <div class="row">
              <p-selectbutton [options]="bulkKinds" [ngModel]="bulkKind()" (ngModelChange)="bulkKind.set($event)" optionLabel="label" optionValue="value" [allowEmpty]="false" />
              <span class="spacer"></span>
              <span class="small muted">{{ bulkEdits().length ? bulkEdits().length + ' modification(s) non enregistrée(s)' : 'Aucune modification' }}</span>
              <p-button label="Enregistrer" [disabled]="!bulkEdits().length || !editable()" (onClick)="saveBulk()" />
            </div>
            <p-table [value]="rows()" [paginator]="rows().length > 30" [rows]="30" styleClass="p-datatable-sm" [scrollable]="true">
              <ng-template #header>
                <tr><th>Libellé ({{ lang().main }})</th><th>Libellé ({{ lang().second }})</th>
                  @if (bulkKind() !== 'class') { <th>{{ bulkKind() === 'relation' ? 'De → Vers' : 'Classe' }}</th> } @else { <th>Est une sorte de</th> }
                  <th>Définition</th></tr>
              </ng-template>
              <ng-template #body let-r>
                <tr>
                  <td><input pInputText [(ngModel)]="r.label" (ngModelChange)="touch()" [disabled]="!editable()" [attr.aria-label]="'Libellé de ' + r.name" /></td>
                  <td><input pInputText [(ngModel)]="r.translation" (ngModelChange)="touch()" [disabled]="!editable()" [attr.aria-label]="'Traduction de ' + r.name" /></td>
                  <td class="small">{{ r.where }}</td>
                  <td><textarea pTextarea [(ngModel)]="r.definition" (ngModelChange)="touch()" rows="1" [autoResize]="true" [disabled]="!editable()" [attr.aria-label]="'Définition de ' + r.name"></textarea></td>
                </tr>
              </ng-template>
            </p-table>
          </section>
        </p-tabpanel>
        <p-tabpanel value="ask">
          <section class="card stack">
            <p class="lead">Décrivez le changement avec vos mots ; il est traduit en modifications que vous pouvez relire avant de les appliquer.</p>
            <textarea pTextarea [(ngModel)]="ask" rows="3" placeholder="Une formule a un nombre maximal d’emprunts." aria-label="Changement souhaité"></textarea>
            <div><p-button label="Prévisualiser" [disabled]="!ask.trim() || previewing()" [loading]="previewing()" (onClick)="previewAsk()" /></div>
            @if (preview(); as pv) {
              @if (!pv.length) { <p class="muted">Aucune modification n’a pu en être tirée : soyez plus précis.</p> }
              @for (r of pv; track $index; let i = $index) {
                <label class="row">
                  <p-checkbox [binary]="true" [(ngModel)]="picked[i]" [disabled]="!r.applied" />
                  <span>{{ r.applied ? r.message : 'Impossible : ' + r.message }}<br><span class="small muted">{{ r.edit.definition || r.edit.rationale }}</span></span>
                </label>
              }
              @if (pv.length) { <div><p-button label="Appliquer la sélection" (onClick)="applyAsk()" /></div> }
            }
          </section>
        </p-tabpanel>
      </p-tabpanels>
    </p-tabs>

    <app-element-dialog [(draft)]="draft" />
  `,
})
export class ModelPage {
  store = inject(ProjectStore);
  private api = inject(Api);
  editable = computed(() => this.store.stage() === 'model_review');
  tab = signal<'explorer' | 'questions' | 'bulk' | 'ask'>('explorer');
  selected = signal<string | null>(null);
  draft = signal<ElementDraft | null>(null);
  limit = signal(10);
  dismissed = signal<Set<string>>(new Set());
  ask = '';
  previewing = signal(false);
  preview = signal<EditResult[] | null>(null);
  picked: boolean[] = [];
  bulkKind = signal<ElementKind>('class');
  bulkKinds = (Object.keys(KIND_PLURAL) as ElementKind[]).map(k => ({ label: KIND_PLURAL[k], value: k }));
  rows = signal<{ name: string; label: string; translation: string; definition: string; where: string }[]>([]);
  private rowsVersion = signal(0);

  lang = computed(() => {
    const c = this.store.state()?.config;
    const main = c?.language ?? 'fr';
    return { main, second: c?.second_language || (main === 'en' ? 'fr' : 'en') };
  });
  errors = computed(() => (this.store.view()?.issues ?? []).filter(i => i.severity === 'error').length);
  questionsLabel = computed(() => {
    const cov = this.store.view()?.coverage ?? [];
    const gaps = cov.filter(c => c.status === 'gap').length;
    return gaps ? `${gaps} ouverte(s)` : `${cov.length}`;
  });

  items = computed<Item[]>(() => {
    const v = this.store.view();
    if (!v) return [];
    const out: Item[] = [];
    const gone = this.dismissed();
    for (const i of v.issues.filter(i => i.severity === 'error')) {
      const el = this.store.element(i.element);
      out.push({ key: `e-${i.code}-${i.element}`, kind: 'error', title: ISSUE[i.code] ?? i.code, text: this.store.nameOf(i.element), why: i.message,
        element: i.element, elementKind: el?.kind, fix: 'open' });
    }
    for (const d of v.duplicates) {
      out.push({ key: `d-${[d.a, d.b].sort().join('|')}`, kind: 'dup', title: 'Doublon possible', text: `${this.store.nameOf(d.a)} ≈ ${this.store.nameOf(d.b)}`,
        why: d.reason, a: d.a, b: d.b, elementKind: d.kind });
    }
    const removable = new Set(['SPECIFIC_NAME', 'EMPTY_CATEGORY', 'NO_EXAMPLE']);
    const order = ['SPECIFIC_NAME', 'EMPTY_CATEGORY', 'NO_EXAMPLE', 'TWO_CONCEPTS', 'NO_CATEGORY', 'KIND_OR_LINK', 'NO_DEFINITION', 'REDUNDANT_RELATION', 'ISOLATED'];
    const warnings = v.issues.filter(i => i.severity === 'warning' && !['POSSIBLE_DUPLICATE', 'SAME_ENDS'].includes(i.code))
      .sort((a, b) => (order.indexOf(a.code) + 99) % 99 - (order.indexOf(b.code) + 99) % 99);
    for (const i of warnings) {
      const el = this.store.element(i.element);
      out.push({ key: `w-${i.code}-${i.element}`, kind: 'warn', title: ISSUE[i.code] ?? i.code, text: this.store.nameOf(i.element), why: i.message,
        element: i.element, elementKind: el?.kind, fix: removable.has(i.code) ? 'remove' : 'open' });
    }
    for (const c of v.coverage.filter(c => c.status === 'gap')) {
      const q = v.state.model.cqs.find(x => x.id === c.cq_id);
      out.push({ key: `q-${c.cq_id}`, kind: 'question', title: 'Question ouverte', text: `${c.cq_id} — ${q?.text ?? ''}`, why: c.reason, fix: 'gaps' });
    }
    return out.filter(i => !gone.has(i.key));
  });

  bulkEdits = computed<Edit[]>(() => {
    this.rowsVersion();
    const kind = this.bulkKind();
    const edits: Edit[] = [];
    for (const r of this.rows()) {
      const e = this.store.element(r.name)?.e;
      if (!e) continue;
      const change: Partial<Edit> = {};
      if (r.label.trim() !== e.label) change.label = r.label.trim();
      if (r.translation.trim() !== e.translation) change.translation = r.translation.trim();
      if (r.definition.trim() !== e.definition) change.definition = r.definition.trim();
      if (Object.keys(change).length) edits.push(emptyEdit('update', kind, { name: r.name, ...change }));
    }
    return edits;
  });

  constructor() {
    effect(() => {
      const m = this.store.model();
      const kind = this.bulkKind();
      if (!m) return;
      const pool = kind === 'class' ? m.classes : kind === 'relation' ? m.relations : m.attributes;
      this.rows.set(pool.map(e => ({
        name: e.name, label: e.label, translation: e.translation, definition: e.definition,
        where: kind === 'class' ? this.store.nameOf((e as { parent: string | null }).parent ?? '') || '—'
          : kind === 'relation' ? `${this.store.nameOf((e as { domain: string }).domain)} → ${this.store.nameOf((e as { range: string }).range)}`
          : this.store.nameOf((e as { domain: string }).domain),
      })));
    });
  }

  /** The table edits its rows in place: count the changes again. */
  touch(): void { this.rowsVersion.update(v => v + 1); }

  keep(it: Item, keep: string, gone: string): void {
    this.store.edit([emptyEdit('merge', it.elementKind!, { name: gone, merge_into: keep, rationale: 'doublon' })],
      `Fusionné : « ${this.store.nameOf(gone)} » devient un synonyme`);
  }

  apart(it: Item): void {
    this.store.act(this.api.keepApart(this.store.name(), it.a!, it.b!, this.store.me()), 'Gardés distincts : ils ne seront plus proposés');
  }

  remove(it: Item): void {
    if (!it.element || !it.elementKind) return;
    this.store.edit([emptyEdit('remove', it.elementKind, { name: it.element, rationale: it.why })], 'Supprimé');
  }

  open(it: Item): void {
    if (!it.element) return;
    if (it.elementKind === 'class') { this.selected.set(it.element); this.tab.set('explorer'); }
    else if (it.elementKind) this.draft.set({ kind: it.elementKind, name: it.element });
  }

  dismiss(it: Item): void { this.dismissed.update(s => new Set([...s, it.key])); }

  saveBulk(): void { this.store.edit(this.bulkEdits(), `${this.bulkEdits().length} modification(s) enregistrée(s)`); }

  previewAsk(): void {
    this.previewing.set(true);
    this.api.instruct(this.store.name(), this.ask).subscribe({
      next: r => { this.preview.set(r); this.picked = r.map(x => x.applied); this.previewing.set(false); },
      error: e => { this.previewing.set(false); this.store.fail(e); },
    });
  }

  applyAsk(): void {
    const edits = (this.preview() ?? []).filter((_, i) => this.picked[i]).map(r => r.edit);
    this.store.edit(edits, 'Appliqué', () => { this.preview.set(null); this.ask = ''; });
  }
}
