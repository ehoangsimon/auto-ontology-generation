import { Component, computed, effect, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ButtonModule } from 'primeng/button';
import { CheckboxModule } from 'primeng/checkbox';
import { Fix } from '../api/models';
import { PROBLEM } from '../core/fr';
import { ProjectStore } from '../core/project.store';

/** Stop 5: the last review's corrections, all ticked; untick, then publish. */
@Component({
  selector: 'app-final',
  imports: [FormsModule, ButtonModule, CheckboxModule],
  template: `
    @let s = store.state()!;
    <section class="card stack">
      <div>
        <h2>Vérification finale</h2>
        <p class="lead">Une dernière vérification a relevé ce qui a pu échapper aux étapes précédentes. Les corrections sont cochées :
          décochez celles avec lesquelles vous n’êtes pas d’accord, puis publiez.</p>
      </div>
      @for (n of s.final_notes; track $index) { <p class="small muted">{{ n }}</p> }
      @for (g of groups(); track g.problem) {
        <h3>{{ g.title }}</h3>
        @for (f of g.fixes; track f.index) {
          <label class="fix">
            <p-checkbox [binary]="true" [ngModel]="ticked()[f.index]" (ngModelChange)="tick(f.index, $event)" [disabled]="!editable()" />
            <span><b>{{ describe(f.fix) }}</b><br><span class="small muted">{{ f.fix.reason }}</span></span>
          </label>
        }
      } @empty { <p class="muted">Rien à corriger.</p> }
      <div class="head footer">
        <span class="small muted">{{ count() }} correction(s) sur {{ s.fixes.length }} seront appliquées en votre nom.
          Publier écrit le fichier OWL, le schéma d’extraction et le rapport.</span>
        @if (editable()) { <p-button label="Publier" icon="pi pi-send" [disabled]="store.pending()" (onClick)="publish()" /> }
      </div>
    </section>
  `,
  styles: [`
    .fix { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 10px; padding: 10px 0; border-bottom: 1px solid var(--line); cursor: pointer; }
    .footer { border-top: 1px solid var(--line); padding-top: 12px; align-items: center; }
  `],
})
export class FinalPage {
  store = inject(ProjectStore);
  editable = computed(() => this.store.stage() === 'publish_review');
  ticked = signal<boolean[]>([]);
  count = computed(() => this.ticked().filter(Boolean).length);
  groups = computed(() => {
    const fixes = this.store.state()?.fixes ?? [];
    const order = [...new Set(fixes.map(f => f.problem))];
    return order.map(problem => ({
      problem, title: PROBLEM[problem] ?? problem,
      fixes: fixes.map((fix, index) => ({ fix, index })).filter(x => x.fix.problem === problem),
    }));
  });

  constructor() { effect(() => this.ticked.set((this.store.state()?.fixes ?? []).map(f => f.accepted))); }

  tick(i: number, on: boolean): void { this.ticked.update(t => t.map((v, j) => j === i ? on : v)); }

  describe(f: Fix): string {
    const e = f.edit, n = (x: string | null) => this.store.nameOf(x ?? '');
    switch (e.op) {
      case 'merge': return `Fusionner « ${n(e.name)} » dans « ${n(e.merge_into)} »`;
      case 'remove': return `Supprimer « ${n(e.name)} »`;
      case 'add': return `Ajouter ${e.kind === 'class' ? 'la classe' : e.kind === 'relation' ? 'la relation' : 'l’attribut'} « ${e.label} »`;
      default: {
        const parts: string[] = [];
        if (e.label) parts.push(`libellé « ${e.label} »`);
        if (e.translation) parts.push(`libellé anglais « ${e.translation} »`);
        if (e.domain) parts.push(`placé sur « ${n(e.domain)} »`);
        if (e.range) parts.push(`vers « ${n(e.range)} »`);
        if (e.parent !== null && e.parent !== undefined) parts.push(e.parent ? `sorte de « ${n(e.parent)} »` : 'sans parent');
        if (e.definition) parts.push('nouvelle définition');
        return `Modifier « ${n(e.name)} » : ${parts.join(', ') || 'détails'}`;
      }
    }
  }

  publish(): void {
    const accepted = this.ticked().map((on, i) => on ? i : -1).filter(i => i >= 0);
    this.store.approve(undefined, accepted);
  }
}
