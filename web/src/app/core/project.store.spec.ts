import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { MessageService } from 'primeng/api';
import { View } from '../api/models';
import { STEPS, stepOf } from './fr';
import { ProjectStore } from './project.store';
import { UserService } from './user.service';

function view(stage: View['state']['stage']): View {
  return {
    name: 'p', coverage: [], issues: [], duplicates: [], notes: [], catalog: [], stale: false, documents: [], job: null,
    state: {
      config: { title: 'T', namespace: 'x#', prefix: 'p', language: 'fr', second_language: '', annotation_namespace: '' },
      stage, questions: [], chunks: [], terms: [], categories: [], unmodelled: [], model_notes: [], links: [], trial: null,
      trial_signature: '', duplicates: [], fixes: [], final_notes: [], revision: 1, approvals: {},
      model: {
        classes: [{ name: 'FONDS', label: 'Fonds', translation: 'Fund', definition: '', synonyms: [], translation_synonyms: [], evidence: [], origin: 'category', locked: true, rationale: '', parent: null },
                  { name: 'FONDS_SECONDAIRE', label: 'Fonds secondaire', translation: '', definition: '', synonyms: [], translation_synonyms: [], evidence: [], origin: 'llm', locked: false, rationale: '', parent: 'FONDS' }],
        relations: [], attributes: [], cqs: [], rejected: [], examples: [], kept_apart: [],
      },
    },
  };
}

describe('ProjectStore', () => {
  let store: ProjectStore;
  let http: HttpTestingController;
  let messages: MessageService;

  beforeEach(() => {
    TestBed.configureTestingModule({ providers: [ProjectStore, MessageService, provideHttpClient(), provideHttpClientTesting()] });
    store = TestBed.inject(ProjectStore);
    http = TestBed.inject(HttpTestingController);
    messages = TestBed.inject(MessageService);
  });

  it('reads labels in the chosen language and walks up the hierarchy', () => {
    store.view.set(view('model_review'));
    expect(store.nameOf('FONDS')).toBe('Fonds');
    store.lang.set('en');
    expect(store.nameOf('FONDS')).toBe('Fund');
    expect(store.nameOf('FONDS_SECONDAIRE')).toBe('Fonds secondaire'); // no English label: the French one
    expect(store.ancestors('FONDS_SECONDAIRE')).toEqual(['FONDS_SECONDAIRE', 'FONDS']);
  });

  it('asks for a name before any decision', () => {
    TestBed.inject(UserService).set('');
    const spy = spyOn(messages, 'add');
    store.approve('trial');
    http.expectNone(() => true);
    expect(spy.calls.mostRecent().args[0].summary).toContain('nom');
  });

  it('approves, then starts the next step', () => {
    TestBed.inject(UserService).set('Expert');
    store.name.set('p');
    store.approve('trial');
    const approve = http.expectOne('/api/projects/p/approve');
    expect(approve.request.body).toEqual({ by: 'Expert', accepted: null });
    approve.flush(view('trial'));
    const job = http.expectOne('/api/projects/p/jobs');
    expect(job.request.body).toEqual({ step: 'trial' });
  });
});

describe('steps', () => {
  it('maps every backend stage to one step of the page', () => {
    expect(stepOf('categories')).toBe(STEPS.findIndex(s => s.key === 'vocabulary_review'));
    expect(stepOf('checking')).toBe(STEPS.findIndex(s => s.key === 'final_review'));
    expect(stepOf('published')).toBe(STEPS.length - 1);
  });
});
