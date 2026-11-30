import { Component } from '@angular/core';
import { RouterOutlet } from '@angular/router';
import { ConfirmDialogModule } from 'primeng/confirmdialog';
import { ToastModule } from 'primeng/toast';

@Component({
  selector: 'app-root',
  imports: [RouterOutlet, ToastModule, ConfirmDialogModule],
  template: `<p-toast position="bottom-right" /><p-confirmdialog [style]="{ width: 'min(480px, 95vw)' }" /><router-outlet />`,
})
export class App {}
