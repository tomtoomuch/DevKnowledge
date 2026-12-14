import { HttpClient } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';

export interface IngestionSource {
  source_id: string;
  label: string;
}

export interface IngestionJob {
  job_id: string;
  source_id: string;
  state: 'queued' | 'running' | 'completed' | 'partial' | 'failed';
  created_at: string;
  result: {
    imported?: number;
    unchanged?: number;
    unsupported?: number;
    error_count?: number;
    errors?: { path: string; code: string }[];
    code?: string;
  } | null;
}

@Injectable({ providedIn: 'root' })
export class IngestionApiService {
  private readonly http = inject(HttpClient);

  sources() {
    return this.http.get<{ items: IngestionSource[]; formats: string[] }>('/api/v1/sources');
  }

  jobs() {
    return this.http.get<{ items: IngestionJob[] }>('/api/v1/ingestions');
  }

  start(sourceId: string) {
    return this.http.post<IngestionJob>('/api/v1/ingestions', { source_id: sourceId });
  }
}
