import { Injectable, signal } from '@angular/core';

/**
 * Who is deciding. In the existing interface this comes from the SSO session; here it is typed once
 * and remembered in this browser.
 */
@Injectable({ providedIn: 'root' })
export class UserService {
  private static KEY = 'ontologie.nom';
  readonly name = signal(UserService.read());

  set(value: string): void {
    this.name.set(value.trim());
    try { localStorage.setItem(UserService.KEY, value.trim()); } catch { /* private window: kept for this session only */ }
  }

  private static read(): string {
    try { return localStorage.getItem(UserService.KEY) ?? ''; } catch { return ''; }
  }
}
