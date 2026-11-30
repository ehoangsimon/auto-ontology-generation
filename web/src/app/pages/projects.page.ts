import { Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';
import { MessageService } from 'primeng/api';
import { ButtonModule } from 'primeng/button';
import { DialogModule } from 'primeng/dialog';
import { InputTextModule } from 'primeng/inputtext';
import { SelectModule } from 'primeng/select';
import { TableModule } from 'primeng/table';
import { TagModule } from 'primeng/tag';
import { Api } from '../api/api.service';
import { Summary } from '../api/models';
import { STAGE, date } from '../core/fr';
import { environment } from '../../environments/environment';

/** Every domain ontology, and the way to start a new one. */
@Component({
  selector: 'app-projects',
  imports: [FormsModule, ButtonModule, DialogModule, InputTextModule, SelectModule, TableModule, TagModule],
  template: `
    <div class="page">
      <section class="card">
        <div class="head">
          <div>
            <h1>Ontologies de domaine</h1>
            <p class="lead">Chaque ontologie décrit un métier et sert à toutes les bases de connaissances de ce métier :
              l’ingestion s’en sert pour reconnaître les faits dans les documents.</p>
          </div>
          <div class="row">
            @if (demo) { <p-button label="Charger la démo" severity="secondary" [outlined]="true" (onClick)="loadDemo()" /> }
            <p-button label="Nouvelle ontologie de domaine" icon="pi pi-plus" (onClick)="creating.set(true)" />
          </div>
        </div>
        <p-table [value]="projects()" [loading]="loading()" styleClass="mt-3" [rowHover]="true">
          <ng-template #header>
            <tr><th>Domaine</th><th>Étape</th><th>État</th><th>Mis à jour</th></tr>
          </ng-template>
          <ng-template #body let-p>
            <tr (click)="open(p.name)" class="clickable" tabindex="0" (keydown.enter)="open(p.name)">
              <td><b>{{ p.title }}</b><div class="small muted mono">{{ p.name }}</div></td>
              <td>{{ stage(p) }}</td>
              <td>
                @if (p.job?.status === 'running' || p.job?.status === 'queued') { <p-tag severity="info" [value]="'En cours : ' + p.job.label" />
                } @else if (p.job?.status === 'failed') { <p-tag severity="danger" value="Étape interrompue" />
                } @else if (p.stage === 'published') { <p-tag severity="success" value="Publiée" />
                } @else { <p-tag severity="warn" value="À relire" /> }
              </td>
              <td class="muted">{{ when(p.updated) }}</td>
            </tr>
          </ng-template>
          <ng-template #emptymessage>
            <tr><td colspan="4" class="muted">Aucune ontologie pour l’instant : créez la première.</td></tr>
          </ng-template>
        </p-table>
      </section>
    </div>

    <p-dialog header="Nouvelle ontologie de domaine" [visible]="creating()" (visibleChange)="creating.set($event)" [modal]="true" [style]="{ width: 'min(520px, 95vw)' }">
      <form class="stack" (ngSubmit)="create()">
        <label for="title" class="small">Nom du domaine</label>
        <input pInputText id="title" name="title" [(ngModel)]="title" placeholder="ex. Santé collective" required autofocus />
        <label for="lang" class="small">Langue principale des libellés</label>
        <p-select inputId="lang" name="lang" [options]="languages" [(ngModel)]="language" optionLabel="label" optionValue="value" />
        <p class="small muted">Le nom court et l’espace de noms sont déduits du nom du domaine.</p>
        <div class="row" style="justify-content:flex-end">
          <p-button label="Annuler" severity="secondary" [text]="true" (onClick)="creating.set(false)" />
          <p-button label="Créer" type="submit" [disabled]="!title.trim()" />
        </div>
      </form>
    </p-dialog>
  `,
  styles: [`.clickable { cursor: pointer; } :host ::ng-deep .mt-3 { margin-top: 12px; display: block; }`],
})
export class ProjectsPage {
  private api = inject(Api);
  private router = inject(Router);
  private toast = inject(MessageService);
  demo = environment.demo;
  projects = signal<Summary[]>([]);
  loading = signal(true);
  creating = signal(false);
  title = '';
  language = 'fr';
  languages = [{ label: 'Français (libellés aussi en anglais)', value: 'fr' }, { label: 'Anglais (libellés aussi en français)', value: 'en' }];

  constructor() { this.reload(); }

  reload(): void {
    this.api.projects().subscribe({
      next: p => { this.projects.set(p); this.loading.set(false); },
      error: () => { this.loading.set(false); this.toast.add({ severity: 'error', summary: 'Le service ne répond pas' }); },
    });
  }

  stage(p: Summary): string { return STAGE[p.stage]; }
  when(iso: string): string { return date(iso); }
  open(name: string): void { this.router.navigate(['/ontologies', name]); }

  create(): void {
    this.api.create(this.title, this.language).subscribe({
      next: v => { this.creating.set(false); this.router.navigate(['/ontologies', v.name, 'entrees']); },
      error: e => this.toast.add({ severity: 'error', summary: 'Création impossible', detail: e.error?.detail ?? '' }),
    });
  }

  loadDemo(): void {
    this.api.demo().subscribe(v => this.router.navigate(['/ontologies', v.name, 'entrees']));
  }
}
