import { Component, computed, effect, inject, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { NavigationEnd, Router, RouterLink, RouterOutlet } from '@angular/router';
import { ConfirmationService } from 'primeng/api';
import { ButtonModule } from 'primeng/button';
import { DrawerModule } from 'primeng/drawer';
import { InputTextModule } from 'primeng/inputtext';
import { MessageModule } from 'primeng/message';
import { SelectButtonModule } from 'primeng/selectbutton';
import { filter } from 'rxjs';
import { Api } from '../api/api.service';
import { STEPS, date, stepOf } from '../core/fr';
import { ProjectStore } from '../core/project.store';
import { UserService } from '../core/user.service';
import { HelpService } from '../shared/help.service';
import { JobPanelComponent } from '../shared/job-panel.component';

/** One domain ontology: header, steps, the running job, help; the step itself in the outlet. */
@Component({
  selector: 'app-shell',
  imports: [RouterOutlet, RouterLink, FormsModule, ButtonModule, DrawerModule, InputTextModule, SelectButtonModule, MessageModule, JobPanelComponent],
  providers: [ProjectStore],
  template: `
    <div class="page">
      <header class="head">
        <div>
          <a routerLink="/" class="small muted crumb">Ontologies de domaine</a>
          <h1>{{ store.state()?.config?.title ?? '…' }}</h1>
        </div>
        <div class="row">
          <label class="small muted" for="me">Vous</label>
          <input pInputText id="me" class="me" [ngModel]="user.name()" (ngModelChange)="user.set($event)" placeholder="Votre nom" />
          <p-selectbutton [options]="langs" [ngModel]="store.lang()" (ngModelChange)="store.lang.set($event)" optionLabel="label" optionValue="value"
                          ariaLabelledBy="langs" [allowEmpty]="false" size="small" />
          <p-button label="Aide de l’étape" icon="pi pi-question-circle" severity="secondary" [outlined]="true" (onClick)="helpOpen.set(true)" />
          <p-button label="Glossaire" icon="pi pi-book" severity="secondary" [outlined]="true" (onClick)="glossaryOpen.set(true)" />
          <p-button label="Historique" icon="pi pi-history" severity="secondary" [text]="true" (onClick)="openHistory()" />
        </div>
      </header>

      <nav class="steps" aria-label="Étapes">
        @for (s of steps; track s.key; let i = $index) {
          <a class="step" [class.done]="i < current()" [class.on]="i === viewing()" [class.locked]="i > current()"
             [routerLink]="i <= current() ? s.path : null" [attr.aria-disabled]="i > current()" [attr.aria-current]="i === viewing() ? 'step' : null">
            <span class="n">@if (i < current()) { <i class="pi pi-check"></i> } @else { {{ i }} }</span>
            <span>{{ s.title }}<small>{{ s.hint }}</small></span>
          </a>
        }
      </nav>

      @if (viewing() >= 0 && viewing() < current() && reopenable()) {
        <p-message severity="info" styleClass="w-full">
          <div class="row">
            <span>Étape validée{{ approvedBy() ? ' par ' + approvedBy() : '' }}. Pour la modifier, rouvrez-la : les étapes suivantes devront être validées à nouveau.</span>
            <span class="spacer"></span>
            <p-button label="Rouvrir cette étape" size="small" [outlined]="true" (onClick)="reopen()" />
          </div>
        </p-message>
      }

      <app-job-panel />

      @if (store.view()) { <router-outlet /> } @else { <p class="muted">Chargement…</p> }
    </div>

    <p-drawer [visible]="helpOpen()" (visibleChange)="helpOpen.set($event)" position="right" [style]="{ width: 'min(460px, 100vw)' }"
              header="Comment fonctionne cette étape">
      @let page = helpPage();
      @if (page) {
        <div class="stack">
          <h3>{{ page.title }}</h3>
          <h3>À quoi elle sert</h3><p>{{ page.purpose }}</p>
          <h3>Que faire</h3><p>{{ page.do }}</p>
          <h3>Ce que cela change</h3><p>{{ page.impact }}</p>
          <p class="small muted">Les mots comme classe, attribut ou relation sont expliqués dans le
            <a href="" (click)="$event.preventDefault(); helpOpen.set(false); glossaryOpen.set(true)">glossaire</a>.</p>
        </div>
      }
    </p-drawer>

    <p-drawer [visible]="glossaryOpen()" (visibleChange)="glossaryOpen.set($event)" position="right" [style]="{ width: 'min(460px, 100vw)' }" header="Glossaire">
      <dl class="glossary">
        @for (g of glossary(); track g[0]) { <dt>{{ g[0] }}</dt><dd>{{ g[1] }}</dd> }
      </dl>
    </p-drawer>

    <p-drawer [visible]="historyOpen()" (visibleChange)="historyOpen.set($event)" position="right" [style]="{ width: 'min(520px, 100vw)' }" header="Historique des décisions">
      <ol class="history">
        @for (h of history(); track $index) {
          <li><span class="small muted">{{ when(h['at']) }} · {{ h['by'] === 'llm' ? 'proposition automatique' : h['by'] }}</span><br>{{ describe(h) }}</li>
        } @empty { <li class="muted">Rien pour l’instant.</li> }
      </ol>
    </p-drawer>
  `,
  styles: [`
    .crumb { text-decoration: none; } .crumb:hover { text-decoration: underline; }
    .me { width: 150px; }
    .steps { display: flex; overflow-x: auto; background: var(--card); border: 1px solid var(--line); border-radius: var(--radius); }
    .step { flex: 1 0 auto; display: flex; gap: 8px; align-items: center; padding: 10px 14px; color: var(--muted); text-decoration: none; border-bottom: 3px solid transparent; }
    .step:not(.locked):hover { background: #f7f7f8; }
    .step.locked { cursor: not-allowed; opacity: .55; }
    .step .n { width: 24px; height: 24px; border-radius: 50%; display: grid; place-items: center; font-size: 12px; font-weight: 600; background: #f0f0f2; flex: none; }
    .step.done .n { background: var(--ok-soft); color: var(--ok); }
    .step.on { color: var(--text); font-weight: 600; border-bottom-color: var(--brand-blue); }
    .step.on .n { background: var(--brand-blue); color: #fff; }
    .step small { display: block; font-weight: 400; font-size: 11px; color: var(--muted); }
    .glossary dt { font-weight: 650; color: var(--brand-brown); margin-top: 14px; }
    .glossary dd { margin: 2px 0 0; color: var(--text); }
    .history { list-style: none; padding: 0; margin: 0; display: grid; gap: 10px; }
  `],
})
export class ShellPage {
  readonly name = input.required<string>();
  store = inject(ProjectStore);
  user = inject(UserService);
  private api = inject(Api);
  private router = inject(Router);
  private help = inject(HelpService);
  private confirm = inject(ConfirmationService);

  steps = STEPS;
  langs = [{ label: 'FR', value: 'fr' }, { label: 'EN', value: 'en' }];
  helpOpen = signal(false);
  glossaryOpen = signal(false);
  historyOpen = signal(false);
  history = signal<Record<string, unknown>[]>([]);
  private url = signal(this.router.url);

  readonly current = computed(() => stepOf(this.store.stage()));
  readonly viewing = computed(() => {
    const path = this.url().split('?')[0].split('/').pop() ?? '';
    return STEPS.findIndex(s => s.path === path);
  });
  readonly reopenable = computed(() => ['vocabulary_review', 'categories_review', 'model_review', 'final_review'].includes(STEPS[this.viewing()]?.key));
  readonly approvedBy = computed(() => this.store.state()?.approvals?.[STEPS[this.viewing()]?.key] ?? '');
  readonly helpPage = computed(() => {
    const key = STEPS[Math.max(0, this.viewing())]?.key;
    return this.help.help()?.pages[key] ?? null;
  });
  readonly glossary = computed(() => Object.entries(this.help.help()?.glossary ?? {}));
  private lastStage = '';

  constructor() {
    this.help.load();
    this.router.events.pipe(filter(e => e instanceof NavigationEnd)).subscribe(() => this.url.set(this.router.url));
    effect(() => this.store.open(this.name()));
    // follow the work: when a step finishes, show the stop it leads to
    effect(() => {
      const stage = this.store.stage();
      if (!this.store.view() || stage === this.lastStage) return;
      const first = !this.lastStage;
      this.lastStage = stage;
      if (first ? this.viewing() < 0 || this.viewing() > this.current() : this.viewing() < this.current()) {
        this.router.navigate(['/ontologies', this.name(), STEPS[this.current()].path], { replaceUrl: first });
      }
    });
  }

  reopen(): void {
    const key = STEPS[this.viewing()].key;
    this.confirm.confirm({
      header: 'Rouvrir cette étape ?',
      message: 'Vos modifications validées sont gardées. Les étapes suivantes devront être validées à nouveau.',
      acceptLabel: 'Rouvrir', rejectLabel: 'Annuler',
      accept: () => this.store.act(this.api.reopen(this.name(), key, this.user.name()), 'Étape rouverte'),
    });
  }

  openHistory(): void {
    this.api.history(this.name()).subscribe(h => { this.history.set([...h].reverse().slice(0, 80)); this.historyOpen.set(true); });
  }

  when(v: unknown): string { return date(String(v ?? '')); }

  describe(h: Record<string, unknown>): string {
    const action: Record<string, string> = {
      create: 'Création du projet', add_document: 'Document ajouté', remove_document: 'Document retiré', propose_vocabulary: 'Vocabulaire proposé',
      update_terms: 'Vocabulaire modifié', merge_terms: 'Termes fusionnés', propose_categories: 'Catégories proposées',
      update_categories: 'Catégories modifiées', propose_model: 'Modèle rédigé', edit: 'Modification', approve: 'Validation',
      reopen: 'Étape rouverte', run_trial: 'Essai lancé', propose_links: 'Liens standard proposés', decide_link: 'Décision sur un lien',
      final_check: 'Dernière vérification', keep_apart: 'Gardés distincts', set_question_kind: 'Type de question', retry_gaps: 'Questions ouvertes reprises',
      copied: 'Copie d’un projet',
    };
    const text = action[String(h['action'])] ?? String(h['action']);
    return h['message'] ? `${text} : ${h['message']}` : text;
  }
}
