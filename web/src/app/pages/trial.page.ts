import { Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ButtonModule } from 'primeng/button';
import { MessageModule } from 'primeng/message';
import { SelectButtonModule } from 'primeng/selectbutton';
import { TableModule } from 'primeng/table';
import { TabsModule } from 'primeng/tabs';
import { TagModule } from 'primeng/tag';
import { Api } from '../api/api.service';
import { Link } from '../api/models';
import { ProjectStore } from '../core/project.store';
import { ElementDialogComponent, ElementDraft } from '../shared/element-dialog.component';
import { ExplorerComponent } from '../shared/explorer.component';
import { QuestionsComponent } from '../shared/questions.component';

/** Stop 4: the model applied to the documents, what it misses, and optional standard links. */
@Component({
  selector: 'app-trial',
  imports: [FormsModule, ButtonModule, MessageModule, SelectButtonModule, TableModule, TabsModule, TagModule, ElementDialogComponent, ExplorerComponent, QuestionsComponent],
  template: `
    @let v = store.view()!;
    @let t = v.state.trial;
    @if (!t) {
      <section class="card"><p class="muted">L’essai n’a pas encore été lancé.</p>
        @if (store.stage() === 'trial' && !store.running()) { <p-button label="Lancer l’essai" (onClick)="store.start('trial')" /> }</section>
    } @else {
      <div class="kpis">
        <div class="card kpi"><div class="value">{{ answered() }} / {{ graphQuestions() }}</div><div class="label">questions qui renvoient des données</div></div>
        <div class="card kpi"><div class="value">{{ t.nodes.length }}</div><div class="label">choses trouvées dans vos documents</div></div>
        <div class="card kpi"><div class="value">{{ t.unmapped.length }}</div><div class="label">faits que le modèle ne sait pas exprimer</div></div>
        <div class="card kpi"><div class="value">{{ t.violations.length }}</div><div class="label">faits refusés car contraires au modèle</div></div>
      </div>
      <section class="card stack">
        <div class="head">
          <div>
            <h2>Essai sur vos documents</h2>
            <p class="lead">Le modèle a servi à lire vos documents une fois, comme le fera l’ingestion. Vérifiez les réponses,
              puis ajoutez ce qui manque clairement.</p>
          </div>
          @if (editable()) {
            <div class="row">
              @if (v.stale) { <p-button label="Relancer l’essai" icon="pi pi-refresh" [disabled]="store.running()" (onClick)="store.start('trial')" /> }
              <p-button label="Valider" icon="pi pi-check" [disabled]="v.stale || store.running()" (onClick)="store.approve('final_check')" />
            </div>
          }
        </div>
        @if (v.stale) { <p-message severity="warn" text="Le modèle a changé depuis l’essai : relancez-le avant de valider." /> }
      </section>

      <p-tabs [value]="tab()" (valueChange)="tab.set($any($event))">
        <p-tablist>
          <p-tab value="questions">Questions</p-tab>
          <p-tab value="missing">Ce qui manque <p-tag [value]="'' + missing().length" severity="secondary" /></p-tab>
          <p-tab value="data">Données extraites</p-tab>
          <p-tab value="model">Modèle</p-tab>
          <p-tab value="links">Liens standard <span class="small muted">(avancé)</span></p-tab>
        </p-tablist>
        <p-tabpanels>
          <p-tabpanel value="questions"><app-questions [editable]="editable()" /></p-tabpanel>

          <p-tabpanel value="missing">
            <section class="card stack">
              <p class="small muted">Les valeurs que la lecture a cherchées dans vos documents sans pouvoir les placer, regroupées par ce qui manque.</p>
              <div class="inbox">
                @for (x of missing(); track x.key) {
                  <div class="inbox-item"><span class="stripe"></span>
                    <div><b>« {{ x.attribute }} » sur {{ store.nameOf(x.cls) }}</b> <p-tag [value]="x.count + ' fois'" severity="secondary" />
                      <div class="why">Ajouter l’attribut à {{ store.nameOf(x.cls) }} permettra de garder cette valeur.</div></div>
                    @if (editable()) { <div class="row"><p-button label="Ajouter" size="small" [outlined]="true" (onClick)="addAttribute(x.attribute, x.cls)" /></div> }
                  </div>
                } @empty { <p class="muted">Aucun attribut manquant.</p> }
              </div>
              <details><summary>Faits refusés, par cause ({{ t.violations.length }})</summary>
                <p-table [value]="causes()" styleClass="p-datatable-sm">
                  <ng-template #body let-c><tr><td>{{ c.cause }}</td><td style="width:6rem; text-align:right">{{ c.count }}</td></tr></ng-template>
                </p-table>
              </details>
              <details><summary>Faits que le modèle ne sait pas exprimer ({{ t.unmapped.length }})</summary>
                <ul class="small">@for (u of t.unmapped; track $index) { <li>{{ u.statement }} <span class="muted">— {{ u.reason }}</span></li> }</ul>
              </details>
              <details><summary>Éléments jamais utilisés à l’essai ({{ t.unused.length }})</summary>
                <p class="small">{{ unused().join(' · ') || '—' }}</p>
              </details>
            </section>
          </p-tabpanel>

          <p-tabpanel value="data">
            <section class="card stack">
              <p-table [value]="t.nodes" [paginator]="t.nodes.length > 25" [rows]="25" styleClass="p-datatable-sm">
                <ng-template #header><tr><th>Classe</th><th>Nom</th><th>Valeurs</th><th>Source</th></tr></ng-template>
                <ng-template #body let-n>
                  <tr><td><p-tag [value]="store.nameOf(n.cls)" severity="info" /></td><td>{{ n.name }}</td>
                    <td class="small">{{ values(n.attributes) }}</td>
                    <td class="small muted">{{ n.evidence[0] ? n.evidence[0].doc + ', p. ' + n.evidence[0].page : '' }}</td></tr>
                </ng-template>
              </p-table>
              <h3>Liens trouvés ({{ t.edges.length }})</h3>
              <p-table [value]="edges()" [paginator]="edges().length > 25" [rows]="25" styleClass="p-datatable-sm">
                <ng-template #body let-e><tr><td>{{ e.from }}</td><td class="rel">{{ e.relation }}</td><td>{{ e.to }}</td></tr></ng-template>
              </p-table>
            </section>
          </p-tabpanel>

          <p-tabpanel value="model"><app-explorer [editable]="editable()" /></p-tabpanel>

          <p-tabpanel value="links">
            <section class="card stack">
              <p class="small muted">Un lien ajoute une ligne au fichier OWL qui pointe vers un terme d’une ontologie publique. Votre élément garde son nom,
                ses libellés et sa définition : rien n’est fusionné ni remplacé. Comparez les définitions, pas les mots. La production ne lit pas ces liens
                aujourd’hui ; ils servent à échanger des données avec d’autres systèmes. « Indécis » vaut un refus.</p>
              @for (k of v.state.links; track k.element) {
                <article class="sentence link">
                  <div class="row"><b>{{ store.nameOf(k.element) }}</b> {{ k.relation === 'equivalent' ? 'veut dire la même chose que' : 'est une sorte plus précise de' }}
                    le terme standard <b>{{ k.ref_label }}</b><span class="spacer"></span><code class="muted">{{ k.iri }}</code></div>
                  <div class="defs">
                    <div class="def"><b>Le vôtre</b><br>{{ store.element(k.element)?.e?.definition || 'sans définition' }}</div>
                    <div class="def"><b>Le standard</b><br>{{ k.ref_definition || 'sans définition' }}</div>
                  </div>
                  <p class="small muted">{{ written(k) }} {{ k.rationale }}</p>
                  @for (w of k.warnings; track $index) { <p-message severity="warn" [text]="w" /> }
                  <p-selectbutton [options]="decisions" [ngModel]="k.decision" (ngModelChange)="decide(k, $event)" optionLabel="label" optionValue="value"
                                  [allowEmpty]="false" [disabled]="!editable()" />
                </article>
              } @empty { <p class="muted">Aucun lien proposé.</p> }
              @if (editable()) { <div><p-button label="Proposer à nouveau" [text]="true" icon="pi pi-refresh" [disabled]="store.running()" (onClick)="store.start('links')" /></div> }
            </section>
          </p-tabpanel>
        </p-tabpanels>
      </p-tabs>
    }
    <app-element-dialog [(draft)]="draft" />
  `,
  styles: [`
    .link { display: grid; gap: 8px; }
    .defs { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
    @media (max-width: 700px) { .defs { grid-template-columns: 1fr; } }
    .def { background: #f7f7f8; border-radius: 8px; padding: 8px 10px; font-size: 12.5px; }
    .rel { color: var(--brand-brown); font-weight: 600; }
  `],
})
export class TrialPage {
  store = inject(ProjectStore);
  private api = inject(Api);
  tab = signal<'questions' | 'missing' | 'data' | 'model' | 'links'>('questions');
  draft = signal<ElementDraft | null>(null);
  editable = computed(() => this.store.stage() === 'final_review');
  decisions = [{ label: 'Accepter', value: 'accepted' }, { label: 'Indécis', value: 'pending' }, { label: 'Refuser', value: 'refused' }];

  private trial = computed(() => this.store.state()?.trial ?? null);
  answered = computed(() => (this.trial()?.answers ?? []).filter(a => a.status === 'answered').length);
  graphQuestions = computed(() => (this.trial()?.answers ?? []).filter(a => a.status !== 'text_only').length);
  missing = computed(() => {
    const counts = new Map<string, { key: string; attribute: string; cls: string; count: number }>();
    for (const v of this.trial()?.violations ?? []) {
      const m = /« (.+?) » n'est pas un attribut de (\w+)/.exec(v);
      if (!m) continue;
      const key = `${m[2]}.${m[1].toLowerCase()}`;
      const row = counts.get(key) ?? { key, attribute: m[1], cls: m[2], count: 0 };
      row.count++;
      counts.set(key, row);
    }
    return [...counts.values()].filter(x => x.count > 1).sort((a, b) => b.count - a.count).slice(0, 20);
  });
  causes = computed(() => {
    const kinds: [RegExp, string][] = [
      [/n'est pas un attribut de/, 'Valeur sur une classe qui n’a pas cet attribut'],
      [/n'est pas un .* valide/, 'Valeur au mauvais format (nombre, date…)'],
      [/valeurs autorisées/, 'Valeur hors de la liste permise'],
      [/classe inconnue/, 'Chose d’une classe que le modèle n’a pas'],
      [/inconnue ou sans extrémité/, 'Lien inconnu ou incomplet'],
      [/domaine ou sa cible/, 'Lien entre des classes qu’il ne relie pas'],
    ];
    const counts = new Map<string, number>();
    for (const v of this.trial()?.violations ?? []) {
      const cause = kinds.find(([re]) => re.test(v))?.[1] ?? 'Autre';
      counts.set(cause, (counts.get(cause) ?? 0) + 1);
    }
    return [...counts.entries()].map(([cause, count]) => ({ cause, count })).sort((a, b) => b.count - a.count);
  });
  unused = computed(() => (this.trial()?.unused ?? []).map(n => this.store.nameOf(n)));
  edges = computed(() => {
    const t = this.trial();
    if (!t) return [];
    const name = new Map(t.nodes.map(n => [n.id, n.name]));
    return t.edges.map(e => ({ from: name.get(e.source) ?? e.source, relation: this.store.nameOf(e.relation), to: name.get(e.target) ?? e.target }));
  });

  values(a: Record<string, string>): string {
    return Object.entries(a).map(([k, v]) => `${this.store.nameOf(k)} = ${v}`).join(' · ');
  }

  /** The label is what the reader looked for; the expert can reword it before adding. */
  addAttribute(label: string, cls: string): void {
    this.draft.set({ kind: 'attribute', preset: { domain: cls, label: label.toLowerCase().replace(/_/g, ' ') } });
  }

  written(k: Link): string {
    const cls = this.store.element(k.element)?.kind === 'class';
    if (cls) return k.relation === 'equivalent'
      ? 'Accepter écrit owl:equivalentClass : tout membre de l’un est membre de l’autre.'
      : 'Accepter écrit rdfs:subClassOf : tout membre du vôtre est aussi membre du terme standard.';
    return k.relation === 'equivalent'
      ? 'Accepter écrit rdfs:subPropertyOf : les propriétés s’écrivent toujours ainsi, comme le demande la production, même quand le sens est le même.'
      : 'Accepter écrit rdfs:subPropertyOf : votre propriété est un cas plus précis du terme standard.';
  }

  decide(k: Link, decision: Link['decision']): void {
    this.store.act(this.api.decideLink(this.store.name(), k.element, decision, this.store.me()), 'Décision enregistrée');
  }
}
