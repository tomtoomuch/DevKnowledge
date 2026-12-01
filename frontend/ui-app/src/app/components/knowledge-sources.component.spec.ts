import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { KnowledgeSourcesComponent } from './knowledge-sources.component';
import { Knowledge } from '../models/knowledge.model';

const knowledge = {knowledge_id: '10000000-0000-0000-0000-000000000001', revision: 3,
  title: 'Guide', content: 'Current', sources: [{title: 'Reference', reference: 'javascript:alert(1)', locator: 'p. 2'}]} as Knowledge;

describe('Knowledge sources and versions', () => {
  let mock: HttpTestingController;
  beforeEach(async () => {
    await TestBed.configureTestingModule({imports: [KnowledgeSourcesComponent], providers: [provideHttpClient(), provideHttpClientTesting()]}).compileComponents();
    mock = TestBed.inject(HttpTestingController);
  });
  afterEach(() => mock.verify());

  it('renders references as inert text and prevents reader mutation', () => {
    const fixture = TestBed.createComponent(KnowledgeSourcesComponent);
    fixture.componentRef.setInput('knowledge', knowledge);
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('javascript:alert(1)');
    expect(fixture.nativeElement.querySelector('a')).toBeNull();
    expect(fixture.nativeElement.querySelector('form')).toBeNull();
    fixture.componentInstance.remove(0);
    mock.expectNone(() => true);
  });

  it('preserves optimistic concurrency and reports a stale edit', () => {
    const fixture = TestBed.createComponent(KnowledgeSourcesComponent);
    fixture.componentRef.setInput('knowledge', knowledge);
    fixture.componentRef.setInput('canEdit', true);
    fixture.detectChanges();
    fixture.componentInstance.remove(0);
    const req = mock.expectOne('/api/v1/knowledges/' + knowledge.knowledge_id);
    expect(req.request.method).toBe('PATCH');
    expect(req.request.headers.get('If-Match')).toBe('"3"');
    expect(req.request.body).toEqual({sources: []});
    req.flush({}, {status: 412, statusText: 'Precondition Failed'});
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('Actualise-la');
  });

  it('discards a late history response after selecting another knowledge', () => {
    const fixture = TestBed.createComponent(KnowledgeSourcesComponent);
    fixture.componentRef.setInput('knowledge', knowledge);
    fixture.detectChanges();
    fixture.componentInstance.loadHistory();
    const req = mock.expectOne(r => r.url.endsWith('/revisions'));
    fixture.componentRef.setInput('knowledge', {...knowledge, knowledge_id: 'other'});
    fixture.detectChanges();
    req.flush({items: [{revision: 1, title: 'Old private response'}], total: 1, skip: 0, limit: 10});
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).not.toContain('Old private response');
  });
});
