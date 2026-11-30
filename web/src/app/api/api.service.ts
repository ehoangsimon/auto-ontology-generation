import { HttpClient } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import { environment } from '../../environments/environment';
import {
  Category, CQKind, Edit, EditResult, Help, Job, JobStep, JobView, Link, Summary, Term, View,
} from './models';

/** One method per route of ontogen/api.py. */
@Injectable({ providedIn: 'root' })
export class Api {
  private http = inject(HttpClient);
  private base = environment.apiUrl;

  private p(name: string, path = ''): string {
    return `${this.base}/projects/${encodeURIComponent(name)}${path}`;
  }

  projects(): Observable<Summary[]> { return this.http.get<Summary[]>(`${this.base}/projects`); }
  create(title: string, language: string): Observable<View> {
    return this.http.post<View>(`${this.base}/projects`, { title, language });
  }
  demo(): Observable<View> { return this.http.post<View>(`${this.base}/demo`, {}); }
  help(): Observable<Help> { return this.http.get<Help>(`${this.base}/help`); }

  view(name: string): Observable<View> { return this.http.get<View>(this.p(name)); }
  history(name: string): Observable<Record<string, unknown>[]> { return this.http.get<Record<string, unknown>[]>(this.p(name, '/history')); }

  upload(name: string, file: File): Observable<View> {
    const form = new FormData();
    form.append('file', file, file.name);
    return this.http.post<View>(this.p(name, '/documents'), form);
  }
  removeDocument(name: string, file: string): Observable<View> {
    return this.http.delete<View>(this.p(name, `/documents/${encodeURIComponent(file)}`));
  }
  setQuestions(name: string, text: string): Observable<View> { return this.http.put<View>(this.p(name, '/questions'), { text }); }

  startJob(name: string, step: JobStep): Observable<Job> { return this.http.post<Job>(this.p(name, '/jobs'), { step }); }
  job(name: string): Observable<JobView> { return this.http.get<JobView>(this.p(name, '/job')); }

  saveTerms(name: string, terms: Term[], by: string): Observable<View> { return this.http.put<View>(this.p(name, '/terms'), { terms, by }); }
  mergeTerms(name: string, source: string, target: string, by: string): Observable<View> {
    return this.http.post<View>(this.p(name, '/terms/merge'), { source, target, by });
  }
  saveCategories(name: string, categories: Category[], by: string): Observable<View> {
    return this.http.put<View>(this.p(name, '/categories'), { categories, by });
  }

  edits(name: string, edits: Edit[], by: string): Observable<EditResult[]> { return this.http.post<EditResult[]>(this.p(name, '/edits'), { edits, by }); }
  instruct(name: string, text: string): Observable<EditResult[]> { return this.http.post<EditResult[]>(this.p(name, '/instruct'), { text }); }
  keepApart(name: string, a: string, b: string, by: string): Observable<View> { return this.http.post<View>(this.p(name, '/keep-apart'), { a, b, by }); }
  questionKind(name: string, id: string, kind: CQKind, by: string): Observable<View> {
    return this.http.post<View>(this.p(name, `/questions/${encodeURIComponent(id)}/kind`), { kind, by });
  }
  decideLink(name: string, element: string, decision: Link['decision'], by: string): Observable<View> {
    return this.http.post<View>(this.p(name, `/links/${encodeURIComponent(element)}`), { decision, by });
  }

  approve(name: string, by: string, accepted?: number[]): Observable<View> {
    return this.http.post<View>(this.p(name, '/approve'), { by, accepted: accepted ?? null });
  }
  reopen(name: string, stage: string, by: string): Observable<View> { return this.http.post<View>(this.p(name, '/reopen'), { stage, by }); }

  files(name: string): Observable<string[]> { return this.http.get<string[]>(this.p(name, '/files')); }
  fileUrl(name: string, file: string): string { return this.p(name, `/files/${encodeURIComponent(file)}`); }
  fileText(name: string, file: string): Observable<string> { return this.http.get(this.fileUrl(name, file), { responseType: 'text' }); }
}
