import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { IngestionComponent } from './ingestion.component';

describe(IngestionComponent.name, () => {
  let fixture: ComponentFixture<IngestionComponent>;
  let http: HttpTestingController;
  const job = {
    job_id: 'a'.repeat(32), source_id: 'inbox', state: 'completed',
    created_at: '2026-12-14T08:00:00Z',
    result: { imported: 2, unchanged: 1, unsupported: 1, error_count: 0 },
  };

  function init(canStart: boolean) {
    fixture.componentRef.setInput('canStart', canStart);
    fixture.detectChanges();
    http.expectOne('/api/v1/sources').flush({
      items: [{ source_id: 'inbox', label: "Dossier d’import" }], formats: ['.md'],
    });
    http.expectOne('/api/v1/ingestions').flush({ items: [] });
    fixture.detectChanges();
  }

  beforeEach(() => {
    TestBed.configureTestingModule({
      imports: [IngestionComponent],
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });
    fixture = TestBed.createComponent(IngestionComponent);
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => http.verify());

  it('starts the configured source and displays its refreshed result', () => {
    init(true);
    (fixture.nativeElement.querySelector('button.primary') as HTMLButtonElement).click();
    const request = http.expectOne('/api/v1/ingestions');
    expect(request.request.method).toBe('POST');
    expect(request.request.body).toEqual({ source_id: 'inbox' });
    request.flush({ ...job, state: 'queued', result: null });
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('En attente');
    fixture.componentInstance.refresh();
    http.expectOne('/api/v1/sources').flush({
      items: [{ source_id: 'inbox', label: "Dossier d’import" }], formats: ['.md'],
    });
    http.expectOne('/api/v1/ingestions').flush({ items: [job] });
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('Importés : 2');
  });

  it('never sends a start request for a read-only account', () => {
    init(false);
    expect(fixture.nativeElement.querySelector('button.primary')).toBeNull();
    fixture.componentInstance.start();
    http.expectNone('/api/v1/ingestions');
  });

  it('shows that the service is not activated when the route is absent', () => {
    fixture.detectChanges();
    const status = http.expectOne('/api/v1/ingestions');
    http.expectOne('/api/v1/sources').flush({}, { status: 404, statusText: 'Not Found' });
    expect(status.cancelled).toBe(true);
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('[role=alert]').textContent).toContain('pas activé');
  });
});
