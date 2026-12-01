import { ChangeDetectionStrategy, Component, DestroyRef, EventEmitter, Input, OnChanges, Output, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormControl, FormGroup, ReactiveFormsModule, Validators } from '@angular/forms';
import { HttpErrorResponse } from '@angular/common/http';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { Knowledge, KnowledgeRevision, KnowledgeSource, RevisionPage } from '../models/knowledge.model';
import { KnowledgeApiService } from '../services/knowledge-api.service';

@Component({
  selector: 'app-knowledge-sources', standalone: true, imports: [CommonModule, ReactiveFormsModule],
  templateUrl: './knowledge-sources.component.html',
  styles: [`:host { display:block; margin-top:1.5rem; } section { border-top:1px solid #d5dce5; padding-top:1rem; }
    label { display:grid; gap:.3rem; margin:.6rem 0; } input { padding:.5rem; } li { margin:.6rem 0; overflow-wrap:anywhere; }
    button { margin:.3rem; padding:.4rem .7rem; } pre { white-space:pre-wrap; overflow-wrap:anywhere; max-height:24rem; overflow:auto; }
    code { overflow-wrap:anywhere; } .error { color:#a51b1b; } .actions { display:flex; flex-wrap:wrap; gap:.4rem; }`],
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class KnowledgeSourcesComponent implements OnChanges {
  @Input({ required: true }) knowledge!: Knowledge;
  @Input() canEdit = false;
  @Output() changed = new EventEmitter<Knowledge>();
  private readonly api = inject(KnowledgeApiService);
  private readonly destroyRef = inject(DestroyRef);
  private epoch = 0;
  readonly error = signal('');
  readonly busy = signal(false);
  readonly history = signal<RevisionPage | null>(null);
  readonly viewed = signal<KnowledgeRevision | null>(null);
  readonly form = new FormGroup({
    title: new FormControl('', { nonNullable: true, validators: [Validators.required, Validators.maxLength(200)] }),
    reference: new FormControl('', { nonNullable: true, validators: [Validators.required, Validators.maxLength(2000)] }),
    locator: new FormControl('', { nonNullable: true, validators: [Validators.maxLength(300)] }),
  });

  ngOnChanges(): void {
    this.epoch++;
    this.error.set(''); this.busy.set(false); this.history.set(null); this.viewed.set(null); this.form.reset();
  }

  add(): void {
    if (this.form.invalid) return;
    const source = this.form.getRawValue();
    if (!source.title.trim() || !source.reference.trim()) return;
    this.save([...(this.knowledge.sources ?? []), source]);
  }

  remove(index: number): void {
    this.save((this.knowledge.sources ?? []).filter((_, i) => i !== index));
  }

  private save(sources: KnowledgeSource[]): void {
    if (!this.canEdit || this.busy() || sources.length > 16) return;
    const epoch = this.epoch;
    this.busy.set(true); this.error.set('');
    this.api.update(this.knowledge.knowledge_id, { sources }, `"${this.knowledge.revision}"`)
      .pipe(takeUntilDestroyed(this.destroyRef)).subscribe({
        next: result => { if (epoch === this.epoch) { this.busy.set(false); if (result.body) this.changed.emit(result.body); } },
        error: error => this.fail(epoch, error),
      });
  }

  loadHistory(skip = 0): void {
    if (this.busy()) return;
    const epoch = this.epoch;
    this.busy.set(true); this.error.set(''); this.viewed.set(null);
    this.api.revisions(this.knowledge.knowledge_id, skip).pipe(takeUntilDestroyed(this.destroyRef)).subscribe({
      next: page => { if (epoch === this.epoch) { this.history.set(page); this.busy.set(false); } },
      error: error => this.fail(epoch, error),
    });
  }

  view(revision: number): void {
    if (this.busy()) return;
    const epoch = this.epoch;
    this.busy.set(true); this.error.set(''); this.viewed.set(null);
    this.api.revision(this.knowledge.knowledge_id, revision).pipe(takeUntilDestroyed(this.destroyRef)).subscribe({
      next: item => { if (epoch === this.epoch) { this.viewed.set(item); this.busy.set(false); } },
      error: error => this.fail(epoch, error),
    });
  }

  private fail(epoch: number, error: unknown): void {
    if (epoch !== this.epoch) return;
    this.busy.set(false);
    this.error.set(error instanceof HttpErrorResponse && error.status === 412
      ? 'La connaissance a changé. Actualise-la avant de modifier ses sources.'
      : 'Consultation ou enregistrement impossible. Vérifie ta session et la disponibilité du service.');
  }
}
