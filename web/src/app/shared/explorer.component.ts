import { Component, computed, inject, input, model, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ConfirmationService, TreeNode } from 'primeng/api';
import { ButtonModule } from 'primeng/button';
import { DialogModule } from 'primeng/dialog';
import { SelectModule } from 'primeng/select';
import { TableModule } from 'primeng/table';
import { TagModule } from 'primeng/tag';
import { TreeModule } from 'primeng/tree';
import { ElementKind, OntClass, emptyEdit } from '../api/models';
import { DATATYPE } from '../core/fr';
import { ProjectStore } from '../core/project.store';
import { ElementDialogComponent, ElementDraft } from './element-dialog.component';
import { NeighbourGraphComponent } from './neighbour-graph.component';

/** The model as Protégé shows it: class tree, everything about the selected class, its neighbours. */
@Component({
  selector: 'app-explorer',
  imports: [FormsModule, ButtonModule, DialogModule, SelectModule, TableModule, TagModule, TreeModule, ElementDialogComponent, NeighbourGraphComponent],
  template: `
    <div class="explorer">
      <section class="card">
        <div class="row" style="justify-content: space-between">
          <h3>Classes ({{ store.model()?.classes?.length }})</h3>
          @if (editable()) { <p-button label="Ajouter" icon="pi pi-plus" size="small" [text]="true" (onClick)="draft.set({ kind: 'class' })" /> }
        </div>
        <p-tree [value]="tree()" selectionMode="single" [selection]="treeSelection()" (selectionChange)="onTree($event)"
                [filter]="true" filterPlaceholder="Rechercher" emptyMessage="Aucune classe" styleClass="tree">
          <ng-template #default let-node>
            <span class="node" [class.category]="node.data.category">
              {{ node.label }}
              @if (node.data.flags.dup) { <span class="mark dup" title="Doublon possible">≈</span> }
              @if (node.data.flags.warn) { <span class="mark" title="À vérifier">!</span> }
              @if (node.data.flags.locked) { <i class="pi pi-lock locked small" title="Validé"></i> }
              @if (node.data.flags.q) { <span class="mark q" [title]="node.data.flags.q + ' question(s)'">{{ node.data.flags.q }}</span> }
            </span>
          </ng-template>
        </p-tree>
        <p class="small muted legend"><span class="mark dup">≈</span> doublon possible · <span class="mark">!</span> à vérifier ·
          <span class="mark q">2</span> questions qui l’utilisent · <i class="pi pi-lock locked"></i> validé</p>
      </section>

      <section class="card detail">
        @let c = current();
        @if (c) {
          <div class="head">
            <div>
              <div class="row">
                <h2>{{ store.label(c) }}</h2>
                <p-tag [value]="c.origin === 'category' ? 'catégorie principale' : 'classe'" [severity]="c.origin === 'category' ? 'contrast' : 'info'" />
                @if (c.locked) { <i class="pi pi-lock locked" title="Validé"></i> }
                <code class="muted">{{ c.name }}</code>
              </div>
              <p class="small muted">{{ store.lang() === 'fr' ? 'Anglais' : 'Français' }} : {{ store.other(c) || '— manquant' }}
                @if (c.synonyms.length || c.translation_synonyms.length) { · aussi : {{ c.synonyms.concat(c.translation_synonyms).join(', ') }} }</p>
            </div>
            @if (editable()) {
              <div class="row">
                <p-button label="Modifier" size="small" [outlined]="true" (onClick)="draft.set({ kind: 'class', name: c.name })" />
                <p-button label="Fusionner dans…" size="small" [outlined]="true" (onClick)="merging.set({ kind: 'class', name: c.name })" />
                <p-button label="Supprimer" size="small" severity="danger" [outlined]="true" (onClick)="remove('class', c.name)" />
              </div>
            }
          </div>
          <p class="definition">{{ c.definition || '' }}@if (!c.definition) { <p-tag severity="warn" value="sans définition : l’ingestion devra deviner" /> }</p>
          @if (parent()) {
            <div class="sentence">Tout(e) <span class="cls">{{ store.label(c) }}</span> est un(e) <a class="cls" href="" (click)="go($event, parent()!.name)">{{ store.label(parent()) }}</a>
              <span class="small muted">et hérite de ses attributs et relations</span></div>
          }
          @for (i of issues(); track i.code + i.message) {
            <div class="sentence issue"><p-tag [severity]="i.severity === 'error' ? 'danger' : 'warn'" [value]="i.severity === 'error' ? 'erreur' : 'à vérifier'" /> {{ i.message }}</div>
          }

          <div class="section"><h3>Attributs ({{ attributes().length }})</h3>
            @if (editable()) { <p-button label="Ajouter un attribut" size="small" [text]="true" icon="pi pi-plus" (onClick)="draft.set({ kind: 'attribute', preset: { domain: c.name } })" /> }</div>
          @if (attributes().length) {
            <p-table [value]="attributes()" styleClass="p-datatable-sm">
              <ng-template #header><tr><th>Attribut</th><th>{{ store.lang() === 'fr' ? 'Anglais' : 'Français' }}</th><th>Type</th><th>Valeurs permises</th><th>Provenance</th><th></th></tr></ng-template>
              <ng-template #body let-a>
                <tr>
                  <td><b>{{ store.label(a) }}</b> @if (a.locked) { <i class="pi pi-lock locked small"></i> }</td>
                  <td class="muted">{{ store.other(a) || '—' }}</td>
                  <td>{{ datatype(a.datatype) }}</td>
                  <td class="small">{{ a.allowed_values.join(', ') || '—' }}</td>
                  <td class="small muted">{{ a.domain === c.name ? 'propre' : 'hérité de ' + store.nameOf(a.domain) }}</td>
                  <td class="actions">@if (editable()) {
                    <p-button icon="pi pi-pencil" size="small" [text]="true" [ariaLabel]="'Modifier ' + a.label" (onClick)="draft.set({ kind: 'attribute', name: a.name })" />
                    <p-button icon="pi pi-trash" size="small" [text]="true" severity="danger" [ariaLabel]="'Supprimer ' + a.label" (onClick)="remove('attribute', a.name)" /> }</td>
                </tr>
              </ng-template>
            </p-table>
          } @else { <p class="small muted">Aucun, propre ou hérité.</p> }

          <div class="section"><h3>Relations ({{ relations().length }})</h3>
            @if (editable()) { <p-button label="Ajouter une relation" size="small" [text]="true" icon="pi pi-plus" (onClick)="draft.set({ kind: 'relation', preset: { domain: c.name } })" /> }</div>
          <div class="stack">
            @for (r of relations(); track r.name) {
              <div class="sentence">
                <a class="cls" href="" (click)="go($event, r.domain)">{{ store.nameOf(r.domain) }}</a>
                <span class="rel">— {{ store.label(r) }} →</span>
                <a class="cls" href="" (click)="go($event, r.range)">{{ store.nameOf(r.range) }}</a>
                <span class="spacer"></span>
                @if (examples(r) ) { <p-tag severity="success" [value]="examples(r) + ' exemple(s) dans les documents'" (click)="showQuotes.set(r.name)" class="clickable" />
                } @else { <p-tag severity="warn" value="aucun exemple dans les documents" /> }
                @if (editable()) {
                  <p-button icon="pi pi-pencil" size="small" [text]="true" [ariaLabel]="'Modifier ' + r.label" (onClick)="draft.set({ kind: 'relation', name: r.name })" />
                  <p-button icon="pi pi-trash" size="small" [text]="true" severity="danger" [ariaLabel]="'Supprimer ' + r.label" (onClick)="remove('relation', r.name)" />
                }
              </div>
            } @empty { <p class="small muted">Aucune.</p> }
          </div>

          <div class="section"><h3>Sources</h3></div>
          @for (e of c.evidence; track $index) {
            <div class="quote" [class.unverified]="!e.verified">« {{ e.quote }} »<cite>{{ e.doc }}, p. {{ e.page }}@if (!e.verified) { — introuvable telle quelle }</cite></div>
          } @empty { <p class="small muted">Aucune citation pour cette classe.</p> }
          @if (editable()) {
            <div style="margin-top: 12px"><p-button label="Ajouter une sous-classe" icon="pi pi-plus" size="small" [outlined]="true" (onClick)="draft.set({ kind: 'class', preset: { parent: c.name } })" /></div>
          }
        } @else {
          <p class="muted">Choisissez une classe dans l’arbre.</p>
        }
      </section>

      <section class="card side">
        @if (current(); as c) {
          <h3>Autour de {{ store.label(c) }}</h3>
          <p class="small muted">Ses voisines directes. Cliquez sur l’une pour l’ouvrir.</p>
          <app-neighbour-graph [center]="c.name" (pick)="selected.set($event)" />
        }
      </section>
    </div>

    <app-element-dialog [(draft)]="draft" />

    <p-dialog header="Fusionner" [visible]="!!merging()" (visibleChange)="!$event && merging.set(null)" [modal]="true" [style]="{ width: 'min(520px, 95vw)' }">
      @if (merging(); as mg) {
        <p class="small">« {{ store.nameOf(mg.name) }} » disparaît : son libellé devient un synonyme de l’élément gardé, et tout ce qui l’utilisait est reporté.</p>
        <p-select [options]="mergeTargets()" [(ngModel)]="mergeInto" optionLabel="label" optionValue="value" [filter]="true" placeholder="Garder plutôt…" appendTo="body" styleClass="w-full" />
        <div class="row" style="justify-content: flex-end; margin-top: 12px">
          <p-button label="Annuler" [text]="true" severity="secondary" (onClick)="merging.set(null)" />
          <p-button label="Fusionner" [disabled]="!mergeInto" (onClick)="merge()" />
        </div>
      }
    </p-dialog>

    <p-dialog header="Exemples dans les documents" [visible]="!!showQuotes()" (visibleChange)="!$event && showQuotes.set(null)" [modal]="true" [style]="{ width: 'min(640px, 95vw)' }">
      @if (showQuotes(); as name) {
        @for (e of store.element(name)?.e?.evidence ?? []; track $index) {
          <div class="quote" [class.unverified]="!e.verified" style="margin-bottom: 8px">« {{ e.quote }} »<cite>{{ e.doc }}, p. {{ e.page }}</cite></div>
        }
      }
    </p-dialog>
  `,
  styles: [`
    .explorer { display: grid; grid-template-columns: 280px minmax(0, 1fr) 340px; gap: 16px; align-items: start; }
    @media (max-width: 1250px) { .explorer { grid-template-columns: 260px minmax(0, 1fr); } .side { grid-column: 1 / -1; } }
    @media (max-width: 760px) { .explorer { grid-template-columns: 1fr; } }
    :host ::ng-deep .tree { padding: 0; border: 0; margin-top: 8px; max-height: 620px; overflow: auto; }
    .node { display: inline-flex; gap: 5px; align-items: center; }
    .node.category { color: var(--brand-brown); font-weight: 650; }
    .mark { font-size: 10px; padding: 0 5px; border-radius: 999px; background: var(--warn-soft); color: var(--warn); }
    .mark.dup { background: var(--bad-soft); color: var(--bad); }
    .mark.q { background: #f0f0f2; color: var(--muted); }
    .legend { margin-top: 10px; }
    .definition { margin: 10px 0; }
    .section { display: flex; justify-content: space-between; align-items: baseline; margin: 18px 0 8px; }
    .issue { margin-top: 6px; }
    .actions { white-space: nowrap; text-align: right; }
    .clickable { cursor: pointer; }
    a.cls { text-decoration: none; } a.cls:hover { text-decoration: underline; }
  `],
})
export class ExplorerComponent {
  store = inject(ProjectStore);
  private confirm = inject(ConfirmationService);
  readonly editable = input(true);
  readonly selected = model<string | null>(null);
  draft = signal<ElementDraft | null>(null);
  merging = signal<{ kind: ElementKind; name: string } | null>(null);
  showQuotes = signal<string | null>(null);
  mergeInto: string | null = null;

  private flags = computed(() => {
    const v = this.store.view();
    const dup = new Set((v?.duplicates ?? []).flatMap(d => [d.a, d.b]));
    const warn = new Set((v?.issues ?? []).filter(i => i.severity !== 'info').map(i => i.element));
    const q = new Map<string, number>();
    for (const cq of this.store.model()?.cqs ?? []) {
      const used = new Set([cq.anchor, ...cq.steps.flatMap(s => { const r = this.store.model()!.relations.find(x => x.name === s.relation); return r ? [r.domain, r.range] : []; })]);
      used.forEach(n => n && q.set(n, (q.get(n) ?? 0) + 1));
    }
    return { dup, warn, q };
  });

  tree = computed<TreeNode[]>(() => {
    const classes = this.store.model()?.classes ?? [];
    const f = this.flags();
    const build = (parent: string | null): TreeNode[] => classes
      .filter(c => (c.parent ?? null) === parent || (parent === null && c.parent && !classes.some(x => x.name === c.parent)))
      .sort((a, b) => Number(b.origin === 'category') - Number(a.origin === 'category') || this.store.label(a).localeCompare(this.store.label(b), 'fr'))
      .map(c => ({
        key: c.name, label: this.store.label(c), expanded: true,
        data: { name: c.name, category: c.origin === 'category', flags: { dup: f.dup.has(c.name), warn: f.warn.has(c.name), locked: c.locked, q: f.q.get(c.name) ?? 0 } },
        children: build(c.name),
      }));
    return build(null);
  });

  current = computed(() => {
    const classes = this.store.model()?.classes ?? [];
    return classes.find(c => c.name === this.selected()) ?? classes[0] ?? null;
  });
  treeSelection = computed(() => {
    const find = (nodes: TreeNode[]): TreeNode | null => {
      for (const n of nodes) { if (n.key === this.current()?.name) return n; const k = find(n.children ?? []); if (k) return k; }
      return null;
    };
    return find(this.tree());
  });
  parent = computed(() => this.store.cls(this.current()?.parent));
  private line = computed(() => this.store.ancestors(this.current()?.name ?? null));
  attributes = computed(() => (this.store.model()?.attributes ?? []).filter(a => this.line().includes(a.domain)));
  relations = computed(() => {
    const line = this.line();
    return (this.store.model()?.relations ?? []).filter(r => line.includes(r.domain) || line.includes(r.range) || r.range === this.current()?.name);
  });
  issues = computed(() => (this.store.view()?.issues ?? []).filter(i => i.element === this.current()?.name && i.severity !== 'info'));
  mergeTargets = computed(() => {
    const mg = this.merging();
    const m = this.store.model();
    if (!mg || !m) return [];
    const pool = mg.kind === 'class' ? m.classes : mg.kind === 'relation' ? m.relations : m.attributes;
    return pool.filter(e => e.name !== mg.name).map(e => ({ label: this.store.label(e), value: e.name }));
  });

  onTree(node: TreeNode | TreeNode[] | null | undefined): void {
    const n = Array.isArray(node) ? node[0] : node;
    if (n?.key) this.selected.set(n.key);
  }

  go(event: Event, name: string): void { event.preventDefault(); this.selected.set(name); }
  datatype(t: keyof typeof DATATYPE): string { return DATATYPE[t]; }
  examples(e: { evidence: { verified: boolean }[] }): number { return e.evidence.filter(x => x.verified).length; }

  remove(kind: ElementKind, name: string): void {
    const what = kind === 'class' ? 'cette classe' : kind === 'relation' ? 'cette relation' : 'cet attribut';
    this.confirm.confirm({
      header: `Supprimer ${what} ?`,
      message: kind === 'class'
        ? 'Ses sous-classes remontent d’un niveau ; les relations et attributs qui l’utilisent sont supprimés. Elle ne sera plus proposée automatiquement.'
        : 'Elle ne sera plus proposée automatiquement.',
      acceptLabel: 'Supprimer', rejectLabel: 'Annuler', acceptButtonStyleClass: 'p-button-danger',
      accept: () => this.store.edit([emptyEdit('remove', kind, { name, rationale: 'retiré par l’expert' })], 'Supprimé'),
    });
  }

  merge(): void {
    const mg = this.merging();
    if (!mg || !this.mergeInto) return;
    const into = this.mergeInto;
    this.store.edit([emptyEdit('merge', mg.kind, { name: mg.name, merge_into: into })], 'Fusionné', () => {
      this.merging.set(null); this.mergeInto = null;
      if (mg.kind === 'class') this.selected.set(into);
    });
  }
}
