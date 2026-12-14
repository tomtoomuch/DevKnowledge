import { HttpErrorResponse } from '@angular/common/http';
import { ChangeDetectionStrategy, Component, DestroyRef, OnInit, inject, input, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { finalize, forkJoin } from 'rxjs';
import { IngestionApiService, IngestionJob, IngestionSource } from '../services/ingestion-api.service';

@Component({
  selector: 'app-ingestion',
  standalone: true,
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './ingestion.component.html',
  styles: [':host { display: block; } article { margin: 1rem 0; padding: 1rem; border: 1px solid #8b949e; border-radius: .75rem; } .actions { display: flex; flex-wrap: wrap; gap: .75rem; align-items: center; } code { overflow-wrap: anywhere; }'],
})
export class IngestionComponent implements OnInit {
  readonly canStart = input(false);
  readonly sources = signal<IngestionSource[]>([]);
  readonly formats = signal<string[]>([]);
  readonly jobs = signal<IngestionJob[]>([]);
  readonly sourceId = signal('');
  readonly busy = signal(false);
  readonly error = signal('');
  readonly stateLabels = {
    queued: "En attente", running: "En cours", completed: "Terminé",
    partial: "Terminé avec erreurs", failed: "Échec",
  } satisfies Record<IngestionJob['state'], string>;
  private readonly api = inject(IngestionApiService);
  private readonly destroyRef = inject(DestroyRef);

  ngOnInit() { this.refresh(); }

  refresh() {
    if (this.busy()) return;
    this.error.set('');
    this.busy.set(true);
    forkJoin({ sources: this.api.sources(), jobs: this.api.jobs() }).pipe(
      takeUntilDestroyed(this.destroyRef),
      finalize(() => this.busy.set(false)),
    ).subscribe({
      next: ({ sources, jobs }) => {
        this.sources.set(sources.items);
        this.formats.set(sources.formats);
        this.jobs.set(jobs.items);
        if (!sources.items.some(item => item.source_id === this.sourceId())) {
          this.sourceId.set(sources.items[0]?.source_id || '');
        }
      },
      error: error => this.showError(error),
    });
  }

  start() {
    if (!this.canStart() || !this.sourceId() || this.busy()) return;
    this.error.set('');
    this.busy.set(true);
    this.api.start(this.sourceId()).pipe(
      takeUntilDestroyed(this.destroyRef),
      finalize(() => this.busy.set(false)),
    ).subscribe({
      next: job => this.jobs.update(items => [job, ...items.filter(item => item.job_id !== job.job_id)].slice(0, 20)),
      error: error => this.showError(error),
    });
  }

  private showError(error: unknown) {
    const status = error instanceof HttpErrorResponse ? error.status : 0;
    this.error.set(status === 404 ? "Le service d’ingestion n’est pas activé sur cette pile."
      : status === 401 ? "Ta session a expiré. Reconnecte-toi."
      : status === 403 ? "Tu n’as pas les droits pour cette opération."
      : status === 409 ? "Un autre import est déjà en cours."
      : "Le service d’ingestion est indisponible. Réessaie.");
  }
}
