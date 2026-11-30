import { Component, computed, effect, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ButtonModule } from 'primeng/button';
import { FileUploadModule } from 'primeng/fileupload';
import { TextareaModule } from 'primeng/textarea';
import { Api } from '../api/api.service';
import { ProjectStore } from '../core/project.store';

/** Documents and competency questions. */
@Component({
  selector: 'app-inputs',
  imports: [FormsModule, ButtonModule, FileUploadModule, TextareaModule],
  template: `
    @let v = store.view()!;
    @let editable = v.state.stage === 'setup';
    <div class="grid2">
      <section class="card stack">
        <h2>Documents</h2>
        <p class="lead">2 à 5 documents qui décrivent bien le domaine : rapports, contrats, procédures. PDF, Word, texte ou Markdown.</p>
        @for (d of v.documents; track d) {
          <div class="sentence"><i class="pi pi-file"></i><b>{{ d }}</b>
            <span class="small muted">{{ parts(d) }}</span>
            <span class="spacer"></span>
            @if (editable) { <p-button icon="pi pi-trash" [text]="true" severity="danger" size="small" [ariaLabel]="'Retirer ' + d" (onClick)="remove(d)" /> }
          </div>
        } @empty { <p class="muted">Aucun document pour l’instant.</p> }
        @if (editable) {
          <p-fileupload mode="basic" [multiple]="true" accept=".pdf,.docx,.txt,.md" [auto]="true" [customUpload]="true"
                        chooseLabel="Ajouter des documents" chooseIcon="pi pi-upload" (uploadHandler)="upload($event.files)" />
        }
      </section>

      <section class="card stack">
        <h2>Questions de compétence</h2>
        <p class="lead">Les questions auxquelles la base doit savoir répondre, comme un utilisateur les poserait. Une par ligne.</p>
        <textarea pTextarea id="questions" [(ngModel)]="text" rows="10" [disabled]="!editable" aria-label="Questions, une par ligne"
                  placeholder="Quelles sont les sociétés en portefeuille du fonds Alpha III ?"></textarea>
        <div class="row">
          <span class="small muted">{{ v.state.questions.length }} question(s) enregistrée(s)</span>
          <span class="spacer"></span>
          @if (editable) { <p-button label="Enregistrer les questions" [outlined]="true" [disabled]="text() === saved()" (onClick)="saveQuestions()" /> }
        </div>
      </section>
    </div>

    @if (editable && !store.running()) {
      <section class="card head">
        <div>
          <h2>Proposer le vocabulaire</h2>
          <p class="lead">Lit chaque partie des documents et propose les mots du domaine, avec leurs citations. Comptez quelques
            minutes à une demi-heure selon la taille des documents.</p>
        </div>
        <p-button label="Lancer" icon="pi pi-play" [disabled]="!v.documents.length || !v.state.questions.length || text() !== saved()"
                  (onClick)="store.start('vocabulary')" />
      </section>
    }
  `,
})
export class InputsPage {
  store = inject(ProjectStore);
  private api = inject(Api);
  text = signal('');
  saved = computed(() => (this.store.state()?.questions ?? []).map(q => q.text).join('\n'));

  constructor() {
    effect(() => this.text.set(this.saved()));
  }

  parts(doc: string): string {
    const n = (this.store.state()?.chunks ?? []).filter(c => c.doc === doc).length;
    return n ? `${n} partie(s)` : '';
  }

  upload(files: File[]): void {
    const name = this.store.name();
    let left = files.length;
    for (const f of files) {
      this.store.act(this.api.upload(name, f), --left === 0 ? `${files.length} document(s) ajouté(s)` : undefined);
    }
  }

  remove(doc: string): void { this.store.act(this.api.removeDocument(this.store.name(), doc), 'Document retiré'); }

  saveQuestions(): void { this.store.act(this.api.setQuestions(this.store.name(), this.text()), 'Questions enregistrées'); }
}
