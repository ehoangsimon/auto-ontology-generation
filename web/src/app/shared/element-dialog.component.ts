import { Component, computed, inject, input, model, output, signal, effect } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ButtonModule } from 'primeng/button';
import { DialogModule } from 'primeng/dialog';
import { InputTextModule } from 'primeng/inputtext';
import { SelectModule } from 'primeng/select';
import { TextareaModule } from 'primeng/textarea';
import { Attribute, Datatype, Edit, ElementKind, OntClass, Relation, emptyEdit } from '../api/models';
import { DATATYPE, KIND, LANG } from '../core/fr';
import { ProjectStore } from '../core/project.store';

export interface ElementDraft {
  kind: ElementKind;
  name?: string; // empty: a new element
  preset?: Partial<{ parent: string; domain: string; range: string; label: string }>;
}

interface Form {
  label: string; translation: string; definition: string; synonyms: string; translation_synonyms: string;
  parent: string | null; domain: string | null; range: string | null; datatype: Datatype; allowed_values: string;
}

/** Add or change one class, relation or attribute. Sends one typed edit with only what changed. */
@Component({
  selector: 'app-element-dialog',
  imports: [FormsModule, ButtonModule, DialogModule, InputTextModule, SelectModule, TextareaModule],
  template: `
    @let d = draft();
    <p-dialog [header]="title()" [visible]="!!d" (visibleChange)="!$event && draft.set(null)" [modal]="true" [style]="{ width: 'min(620px, 96vw)' }">
      @if (d) {
        <form class="form" (ngSubmit)="save()">
          <label for="f-label">Libellé ({{ lang(main) }})</label>
          <input pInputText id="f-label" name="label" [(ngModel)]="f.label" required />
          <label for="f-tr">Libellé ({{ lang(second) }})</label>
          <input pInputText id="f-tr" name="translation" [(ngModel)]="f.translation" />
          @if (d.kind === 'class') {
            <label for="f-parent">Est une sorte de</label>
            <p-select inputId="f-parent" name="parent" [options]="classes()" [(ngModel)]="f.parent" optionLabel="label" optionValue="value" [showClear]="true" [filter]="true" placeholder="aucune (classe du haut)" appendTo="body" />
          }
          @if (d.kind !== 'class') {
            <label for="f-domain">{{ d.kind === 'relation' ? 'De' : 'Sur la classe' }}</label>
            <p-select inputId="f-domain" name="domain" [options]="classes()" [(ngModel)]="f.domain" optionLabel="label" optionValue="value" [filter]="true" appendTo="body" />
          }
          @if (d.kind === 'relation') {
            <label for="f-range">Vers</label>
            <p-select inputId="f-range" name="range" [options]="classes()" [(ngModel)]="f.range" optionLabel="label" optionValue="value" [filter]="true" appendTo="body" />
          }
          @if (d.kind === 'attribute') {
            <label for="f-type">Type de valeur</label>
            <p-select inputId="f-type" name="datatype" [options]="datatypes" [(ngModel)]="f.datatype" optionLabel="label" optionValue="value" appendTo="body" />
            <label for="f-values">Valeurs permises (séparées par ;, vide si libre)</label>
            <input pInputText id="f-values" name="allowed" [(ngModel)]="f.allowed_values" />
          }
          <label for="f-def">Définition</label>
          <textarea pTextarea id="f-def" name="definition" rows="3" [(ngModel)]="f.definition"
                    placeholder="Une phrase qui permet de décider si un passage décrit un cas ou non."></textarea>
          <label for="f-syn">Synonymes ({{ lang(main) }}, séparés par ;)</label>
          <input pInputText id="f-syn" name="synonyms" [(ngModel)]="f.synonyms" />
          <label for="f-syn2">Synonymes ({{ lang(second) }}, séparés par ;)</label>
          <input pInputText id="f-syn2" name="synonyms2" [(ngModel)]="f.translation_synonyms" />
          <div class="row actions">
            <p-button label="Annuler" severity="secondary" [text]="true" (onClick)="draft.set(null)" />
            <p-button [label]="d.name ? 'Enregistrer' : 'Ajouter'" type="submit" [disabled]="!f.label.trim() || (d.kind !== 'class' && !f.domain) || (d.kind === 'relation' && !f.range)" />
          </div>
        </form>
      }
    </p-dialog>
  `,
  styles: [`.form { display: grid; gap: 6px; } .form label { font-size: 12.5px; color: var(--muted); margin-top: 6px; } .actions { justify-content: flex-end; margin-top: 12px; }`],
})
export class ElementDialogComponent {
  private store = inject(ProjectStore);
  readonly draft = model<ElementDraft | null>(null);
  readonly saved = output<void>();
  f: Form = this.blank();
  main = 'fr';
  second = 'en';
  datatypes = (Object.keys(DATATYPE) as Datatype[]).map(k => ({ label: DATATYPE[k], value: k }));
  classes = computed(() => (this.store.model()?.classes ?? []).map(c => ({ label: this.store.label(c), value: c.name }))
    .sort((a, b) => a.label.localeCompare(b.label, 'fr')));
  title = computed(() => {
    const d = this.draft();
    if (!d) return '';
    return d.name ? `Modifier : ${this.store.nameOf(d.name)}` : `Ajouter ${d.kind === 'attribute' ? 'un attribut' : d.kind === 'relation' ? 'une relation' : 'une classe'}`;
  });

  constructor() {
    effect(() => {
      const d = this.draft();
      const cfg = this.store.state()?.config;
      this.main = cfg?.language ?? 'fr';
      this.second = cfg?.second_language || (this.main === 'en' ? 'fr' : 'en');
      if (!d) return;
      const found = d.name ? this.store.element(d.name)?.e : undefined;
      this.f = found ? this.fromElement(found) : { ...this.blank(), ...(d.preset ?? {}) } as Form;
    });
  }

  lang(code: string): string { return LANG[code] ?? code; }

  private blank(): Form {
    return { label: '', translation: '', definition: '', synonyms: '', translation_synonyms: '', parent: null, domain: null, range: null, datatype: 'string', allowed_values: '' };
  }

  private fromElement(e: OntClass | Relation | Attribute): Form {
    return {
      label: e.label, translation: e.translation, definition: e.definition, synonyms: e.synonyms.join('; '),
      translation_synonyms: e.translation_synonyms.join('; '),
      parent: (e as OntClass).parent ?? null, domain: (e as Relation).domain ?? null, range: (e as Relation).range ?? null,
      datatype: (e as Attribute).datatype ?? 'string', allowed_values: ((e as Attribute).allowed_values ?? []).join('; '),
    };
  }

  private list(v: string): string[] { return v.split(';').map(s => s.trim()).filter(Boolean); }

  save(): void {
    const d = this.draft();
    if (!d) return;
    const f = this.f;
    const wanted: Partial<Edit> = {
      label: f.label.trim(), translation: f.translation.trim(), definition: f.definition.trim(),
      synonyms: this.list(f.synonyms), translation_synonyms: this.list(f.translation_synonyms),
      ...(d.kind === 'class' ? { parent: f.parent ?? '' } : { domain: f.domain }),
      ...(d.kind === 'relation' ? { range: f.range } : {}),
      ...(d.kind === 'attribute' ? { datatype: f.datatype, allowed_values: this.list(f.allowed_values) } : {}),
    };
    let edit: Edit;
    if (!d.name) {
      edit = emptyEdit('add', d.kind, { ...wanted, parent: f.parent || null });
    } else {
      const before = this.fromElement(this.store.element(d.name)!.e);
      const changed: Partial<Edit> = {};
      const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);
      for (const [k, v] of Object.entries(wanted) as [keyof Edit, unknown][]) {
        const old = k === 'synonyms' || k === 'translation_synonyms' || k === 'allowed_values'
          ? this.list(String(before[k as keyof Form] ?? '')) : k === 'parent' ? before.parent ?? '' : before[k as keyof Form];
        if (!same(old, v)) (changed as Record<string, unknown>)[k] = v;
      }
      if (!Object.keys(changed).length) { this.draft.set(null); return; }
      edit = emptyEdit('update', d.kind, { name: d.name, ...changed });
    }
    this.store.edit([edit], d.name ? 'Modifié' : 'Ajouté', () => { this.draft.set(null); this.saved.emit(); });
  }
}
