import { Injectable, inject, signal } from '@angular/core';
import { Api } from '../api/api.service';
import { Help } from '../api/models';

/** The help texts of ontogen/help.py, loaded once. */
@Injectable({ providedIn: 'root' })
export class HelpService {
  private api = inject(Api);
  readonly help = signal<Help | null>(null);

  load(): void {
    if (!this.help()) this.api.help().subscribe(h => this.help.set(h));
  }
}
