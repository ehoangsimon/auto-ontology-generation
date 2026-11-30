import { Component, computed, inject, input } from '@angular/core';
import { ButtonModule } from 'primeng/button';
import { MessageModule } from 'primeng/message';
import { ProgressBarModule } from 'primeng/progressbar';
import { JobStep } from '../api/models';
import { ProjectStore } from '../core/project.store';

/** A step running in the background: what it does, how far it is, its log; or why it stopped. */
@Component({
  selector: 'app-job-panel',
  imports: [ButtonModule, ProgressBarModule, MessageModule],
  template: `
    @let j = store.job()?.job;
    @if (j && (store.running() || j.status === 'failed')) {
      <section class="card stack" aria-live="polite">
        <div class="head">
          <div>
            <h2>{{ j.label }}</h2>
            <p class="lead">
              @if (store.running()) {
                Étape en cours, en arrière-plan : vous pouvez fermer cette page, elle continue.
              } @else {
                L’étape s’est arrêtée. Les réponses déjà obtenues sont gardées : la relancer ne refait que ce qui manque.
              }
            </p>
          </div>
          @if (!store.running() && retry()) {
            <p-button label="Relancer" icon="pi pi-refresh" (onClick)="store.start(retry()!)" />
          }
        </div>
        @if (store.running()) {
          @if (progress() !== null) {
            <p-progressbar [value]="progress()!" [showValue]="false" styleClass="h-2" />
          } @else {
            <p-progressbar mode="indeterminate" [style]="{ height: '6px' }" />
          }
        } @else {
          <p-message severity="error" [text]="j.error" />
        }
        <details>
          <summary class="small muted">Journal de l’étape</summary>
          <pre class="log">{{ (store.job()?.log ?? []).join('\n') }}</pre>
        </details>
      </section>
    }
  `,
  styles: [`.log { font-family: var(--mono); font-size: 12px; background: #f7f7f8; border-radius: 8px; padding: 10px; max-height: 260px; overflow: auto; white-space: pre-wrap; margin: 8px 0 0; }`],
})
export class JobPanelComponent {
  store = inject(ProjectStore);
  /** Step to start again after a failure; defaults to the step that failed. */
  readonly step = input<JobStep | null>(null);
  readonly retry = computed(() => this.step() ?? (this.store.job()?.job?.step as JobStep | undefined) ?? null);

  /** "partie 3 sur 28" / "Partie 3 sur 28 lue" in the last lines of the log. */
  readonly progress = computed(() => {
    const log = this.store.job()?.log ?? [];
    for (let i = log.length - 1; i >= 0; i--) {
      const m = /(\d+) sur (\d+)/.exec(log[i]);
      if (m) return Math.min(100, Math.round((+m[1] / +m[2]) * 100));
    }
    return null;
  });
}
