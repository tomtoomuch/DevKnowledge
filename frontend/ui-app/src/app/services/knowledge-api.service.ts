import { HttpClient, HttpParams, HttpResponse } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import { Knowledge, KnowledgePage, KnowledgeQuery, KnowledgeWrite, KnowledgeRevision, RevisionPage } from '../models/knowledge.model';

@Injectable({ providedIn: 'root' })
export class KnowledgeApiService {
  private readonly http = inject(HttpClient);
  private readonly base = '/api/v1/knowledges';

  list(query: KnowledgeQuery): Observable<KnowledgePage> {
    let params = new HttpParams()
      .set('skip', query.skip)
      .set('limit', query.limit);
    if (query.knowledge_type) params = params.set('knowledge_type', query.knowledge_type);
    if (query.status) params = params.set('status', query.status);
    if (query.q) params = params.set('q', query.q);
    if (query.is_favorite !== undefined) params = params.set('is_favorite', query.is_favorite);
    if (query.tag_id) params = params.set('tag_id', query.tag_id);
    if (query.technology_id) params = params.set('technology_id', query.technology_id);
    if (query.technology_version_id) params = params.set('technology_version_id', query.technology_version_id);
    return this.http.get<KnowledgePage>(this.base, { params });
  }

  get(id: string): Observable<HttpResponse<Knowledge>> {
    return this.http.get<Knowledge>(this.resource(id), { observe: 'response' });
  }

  create(payload: KnowledgeWrite): Observable<HttpResponse<Knowledge>> {
    return this.http.post<Knowledge>(this.base, payload, { observe: 'response' });
  }

  update(id: string, payload: Partial<KnowledgeWrite>, etag: string): Observable<HttpResponse<Knowledge>> {
    return this.http.patch<Knowledge>(this.resource(id), payload, {
      observe: 'response', headers: { 'If-Match': etag },
    });
  }

  delete(id: string, etag: string): Observable<void> {
    return this.http.delete<void>(this.resource(id), { headers: { 'If-Match': etag } });
  }

  private resource(id: string): string {
    // ID comes from the KMS, never arbitrary path segments.
    return this.base + '/' + encodeURIComponent(id);
  }

  revisions(id: string, skip = 0): Observable<RevisionPage> {
    return this.http.get<RevisionPage>(this.resource(id) + '/revisions', { params: { skip, limit: 10 } });
  }

  revision(id: string, revision: number): Observable<KnowledgeRevision> {
    return this.http.get<KnowledgeRevision>(this.resource(id) + '/revisions/' + revision);
  }
}
