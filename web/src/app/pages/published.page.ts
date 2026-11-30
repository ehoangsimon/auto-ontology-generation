import { Component, computed, effect, inject, signal } from '@angular/core';
import { DomSanitizer, SafeHtml } from '@angular/platform-browser';
import { ButtonModule } from 'primeng/button';
import { marked } from 'marked';
import { Api } from '../api/api.service';
import { ProjectStore } from '../core/project.store';

/** The published files and the report. */
@Component({
  selector: 'app-published',
  imports: [ButtonModule],
  template: `
    <section class="card stack">
      <div class="head">
        <div>
          <h2>Publiée</h2>
          <p class="lead">L’ingestion des bases de connaissances du domaine utilise désormais ce fichier OWL. Pour améliorer le modèle,
            ouvrez une étape précédente dans la barre des étapes et rouvrez-la.</p>
        </div>
      </div>
      <div class="files">
        @for (f of files(); track f) {
          <a class="file" [href]="url(f)" [attr.download]="f">
            <i class="pi pi-file"></i><b class="mono">{{ f }}</b><span class="small muted">{{ about(f) }}</span>
          </a>
        }
      </div>
    </section>
    @if (report()) { <section class="card report" [innerHTML]="report()"></section> }
  `,
  styles: [`
    .files { display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 12px; }
    .file { display: grid; gap: 4px; padding: 12px; border: 1px solid var(--line); border-radius: var(--radius); text-decoration: none; color: inherit; }
    .file:hover { border-color: var(--brand-blue); }
    .report { overflow-x: auto; }
    :host ::ng-deep .report table { border-collapse: collapse; font-size: 12.5px; }
    :host ::ng-deep .report td, :host ::ng-deep .report th { border: 1px solid var(--line); padding: 4px 8px; vertical-align: top; }
    :host ::ng-deep .report h1, :host ::ng-deep .report h2 { margin: 16px 0 8px; }
  `],
})
export class PublishedPage {
  store = inject(ProjectStore);
  private api = inject(Api);
  private sanitizer = inject(DomSanitizer);
  files = signal<string[]>([]);
  report = signal<SafeHtml | null>(null);

  constructor() {
    effect(() => {
      if (this.store.stage() !== 'published') return;
      const name = this.store.name();
      this.api.files(name).subscribe(f => this.files.set(f));
      this.api.fileText(name, 'report.md').subscribe(md =>
        this.report.set(this.sanitizer.bypassSecurityTrustHtml(marked.parse(md.replace(/</g, '&lt;'), { async: false }) as string)));
    });
  }

  url(f: string): string { return this.api.fileUrl(this.store.name(), f); }
  about(f: string): string {
    return f.endsWith('.owl') ? 'Ontologie pour l’ingestion, libellés en français et en anglais'
      : f.endsWith('.json') ? 'Schéma compact pour les consignes d’extraction' : 'Questions, catalogue, corrections, points ouverts';
  }
}
