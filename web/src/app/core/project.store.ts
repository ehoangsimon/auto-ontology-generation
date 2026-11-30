import { HttpErrorResponse } from '@angular/common/http';
import { Injectable, OnDestroy, computed, inject, signal } from '@angular/core';
import { MessageService } from 'primeng/api';
import { Observable, Subscription, timer } from 'rxjs';
import { Api } from '../api/api.service';
import { Attribute, Edit, EditResult, Element, ElementKind, JobStep, JobView, OntClass, Relation, View } from '../api/models';
import { UserService } from './user.service';

/** The open project: its view, its running job, and every action, with feedback as toasts. One per page. */
@Injectable()
export class ProjectStore implements OnDestroy {
  private api = inject(Api);
  private toast = inject(MessageService);
  private user = inject(UserService);

  readonly name = signal('');
  readonly view = signal<View | null>(null);
  readonly job = signal<JobView | null>(null);
  readonly lang = signal<'fr' | 'en'>('fr');
  readonly pending = signal(false);
  private poll?: Subscription;

  readonly state = computed(() => this.view()?.state ?? null);
  readonly model = computed(() => this.state()?.model ?? null);
  readonly stage = computed(() => this.state()?.stage ?? 'setup');
  readonly running = computed(() => ['queued', 'running'].includes(this.job()?.job?.status ?? this.view()?.job?.status ?? ''));
  readonly me = this.user.name;

  open(name: string): void {
    if (name === this.name()) return;
    this.name.set(name);
    this.view.set(null);
    this.job.set(null);
    this.refresh();
    this.watchJob();
  }

  refresh(): void {
    this.api.view(this.name()).subscribe({ next: v => this.view.set(v), error: e => this.fail(e) });
  }

  // -- background jobs ----------------------------------------------------
  start(step: JobStep): void {
    this.api.startJob(this.name(), step).subscribe({
      next: job => { this.job.set({ job, log: [] }); this.watchJob(true); },
      error: e => this.fail(e),
    });
  }

  /** Follow the project's job; `started`: we just started one, so its end must refresh the view even if it was quick. */
  private watchJob(started = false): void {
    this.poll?.unsubscribe();
    let wasRunning = started;
    this.poll = timer(0, 2000).subscribe(() => {
      this.api.job(this.name()).subscribe({
        next: j => {
          this.job.set(j);
          const live = !!j.job && ['queued', 'running'].includes(j.job.status);
          if (wasRunning && !live) {
            this.refresh();
            if (j.job?.status === 'failed') this.toast.add({ severity: 'error', summary: 'Étape interrompue', detail: j.job.error, life: 10000 });
            else this.toast.add({ severity: 'success', summary: j.job?.label ?? 'Étape terminée', detail: 'Terminé : vous pouvez relire le résultat.' });
          }
          wasRunning = live;
          if (!live) this.poll?.unsubscribe();
        },
        error: () => this.poll?.unsubscribe(),
      });
    });
  }

  // -- actions ------------------------------------------------------------
  /** Run an action that returns the new view. */
  act(call: Observable<View>, ok?: string, then?: () => void): void {
    if (!this.requireName()) return;
    this.pending.set(true);
    call.subscribe({
      next: v => {
        this.view.set(v);
        this.pending.set(false);
        if (ok) this.toast.add({ severity: 'success', summary: ok });
        then?.();
      },
      error: e => { this.pending.set(false); this.fail(e); },
    });
  }

  /** Apply typed edits; report what was refused. */
  edit(edits: Edit[], ok = 'Enregistré', then?: (r: EditResult[]) => void): void {
    if (!this.requireName() || !edits.length) return;
    this.pending.set(true);
    this.api.edits(this.name(), edits, this.me()).subscribe({
      next: results => {
        this.pending.set(false);
        const refused = results.filter(r => !r.applied);
        if (refused.length < results.length) this.toast.add({ severity: 'success', summary: ok });
        for (const r of refused) this.toast.add({ severity: 'warn', summary: 'Non appliqué', detail: r.message, life: 8000 });
        this.refresh();
        then?.(results);
      },
      error: e => { this.pending.set(false); this.fail(e); },
    });
  }

  /** Approve the current stop, then start the step that follows it, if any. */
  approve(next?: JobStep, accepted?: number[]): void {
    this.act(this.api.approve(this.name(), this.me(), accepted), 'Validé', () => next && this.start(next));
  }

  requireName(): boolean {
    if (this.me()) return true;
    this.toast.add({ severity: 'warn', summary: 'Votre nom est nécessaire', detail: 'Indiquez-le en haut de la page : il est enregistré avec chaque décision.' });
    return false;
  }

  fail(e: unknown): void {
    const detail = e instanceof HttpErrorResponse
      ? (typeof e.error?.detail === 'string' ? e.error.detail : e.status === 0 ? 'Le service ne répond pas.' : e.message)
      : String(e);
    this.toast.add({ severity: 'error', summary: 'Action impossible', detail, life: 10000 });
  }

  // -- reading the model -------------------------------------------------
  label(e: Element | null | undefined): string {
    if (!e) return '';
    return this.lang() === 'en' && e.translation ? e.translation : e.label;
  }

  other(e: Element): string {
    return this.lang() === 'en' ? e.label : e.translation;
  }

  cls(name: string | null | undefined): OntClass | undefined {
    return this.model()?.classes.find(c => c.name === name);
  }

  element(name: string): { kind: ElementKind; e: OntClass | Relation | Attribute } | undefined {
    const m = this.model();
    if (!m) return undefined;
    const c = m.classes.find(x => x.name === name);
    if (c) return { kind: 'class', e: c };
    const r = m.relations.find(x => x.name === name);
    if (r) return { kind: 'relation', e: r };
    const a = m.attributes.find(x => x.name === name);
    return a ? { kind: 'attribute', e: a } : undefined;
  }

  nameOf(name: string): string {
    const found = this.element(name);
    return found ? this.label(found.e) : name;
  }

  ancestors(name: string | null): string[] {
    const out: string[] = [];
    let c = this.cls(name);
    while (c && !out.includes(c.name)) { out.push(c.name); c = this.cls(c.parent); }
    return out;
  }

  ngOnDestroy(): void { this.poll?.unsubscribe(); }
}
