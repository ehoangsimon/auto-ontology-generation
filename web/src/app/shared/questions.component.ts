import { Component, computed, inject, input } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ButtonModule } from 'primeng/button';
import { SelectModule } from 'primeng/select';
import { TagModule } from 'primeng/tag';
import { Api } from '../api/api.service';
import { CQKind } from '../api/models';
import { CQ_KIND } from '../core/fr';
import { ProjectStore } from '../core/project.store';

/** Each competency question: what kind of answer, its path in the model, and what the trial returned. */
@Component({
  selector: 'app-questions',
  imports: [FormsModule, ButtonModule, SelectModule, TagModule],
  template: `
    <div class="stack">
      @if (gaps() && editable()) {
        <div class="row">
          <span class="small muted">{{ gaps() }} question(s) ouverte(s).</span>
          <p-button label="Compléter le modèle pour les questions ouvertes" icon="pi pi-sparkles" size="small" [outlined]="true"
                    [disabled]="store.running()" (onClick)="store.start('gaps')" />
        </div>
      }
      @for (q of rows(); track q.id) {
        <article class="card q">
          <div class="row">
            <b>{{ q.id }}</b><span>{{ q.text }}</span><span class="spacer"></span>
            @switch (q.status) {
              @case ('covered') { <p-tag severity="success" value="couverte" /> }
              @case ('gap') { <p-tag severity="danger" value="ouverte" /> }
              @default { <p-tag severity="secondary" value="réponse tirée du texte" /> }
            }
            @if (q.answer) {
              @switch (q.answer.status) {
                @case ('answered') { <p-tag severity="success" [value]="q.answer.rows + ' résultat(s) à l’essai'" /> }
                @case ('no_data') { <p-tag severity="warn" value="aucune donnée à l’essai" /> }
              }
            }
          </div>
          <div class="row small">
            <label [for]="'kind-' + q.id" class="muted">La réponse est</label>
            <p-select [inputId]="'kind-' + q.id" [options]="kinds" [ngModel]="q.kind" (ngModelChange)="setKind(q.id, $event)" optionLabel="label" optionValue="value"
                      [disabled]="!editable()" size="small" appendTo="body" />
          </div>
          <p class="small"><span class="muted">{{ q.status === 'covered' ? 'Chemin' : 'Pourquoi' }} :</span> {{ q.path || q.reason }}</p>
          @if (q.answer?.sample?.length) { <p class="small"><span class="muted">Exemples :</span> {{ q.answer!.sample.join(' · ') }}</p> }
          @if (q.answer?.status === 'no_data' && q.answer?.reason) { <p class="small muted">{{ q.answer!.reason }}</p> }
          @if (q.cypher) { <details><summary class="small muted">Requête Cypher</summary><pre class="mono">{{ q.cypher }}</pre></details> }
        </article>
      }
    </div>
  `,
  styles: [`.q { padding: 12px 14px; display: grid; gap: 6px; } pre { white-space: pre-wrap; margin: 6px 0 0; }`],
})
export class QuestionsComponent {
  store = inject(ProjectStore);
  private api = inject(Api);
  readonly editable = input(true);
  kinds = (Object.keys(CQ_KIND) as CQKind[]).map(k => ({ label: CQ_KIND[k], value: k }));

  rows = computed(() => {
    const v = this.store.view();
    if (!v) return [];
    const answers = new Map((v.stale ? [] : v.state.trial?.answers ?? []).map(a => [a.cq_id, a]));
    return v.state.model.cqs.map(q => {
      const c = v.coverage.find(x => x.cq_id === q.id);
      return { id: q.id, text: q.text, kind: q.kind, status: c?.status ?? 'gap', path: c?.path ?? '', reason: c?.reason ?? '', cypher: c?.cypher ?? '', answer: answers.get(q.id) };
    });
  });
  gaps = computed(() => this.rows().filter(r => r.status === 'gap').length);

  setKind(id: string, kind: CQKind): void {
    this.store.act(this.api.questionKind(this.store.name(), id, kind, this.store.me()), 'Type de réponse enregistré');
  }
}
