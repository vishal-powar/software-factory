import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable, catchError, throwError } from 'rxjs';

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string) { super(message); }
}

/** All backend calls go through here. In development /api is proxied to the backend (proxy.conf.json). */
@Injectable({ providedIn: 'root' })
export class ApiService {
  private http = inject(HttpClient);

  get<T>(path: string): Observable<T> { return this.wrap(this.http.get<T>(`/api${path}`)); }
  post<T>(path: string, body: unknown): Observable<T> { return this.wrap(this.http.post<T>(`/api${path}`, body)); }
  put<T>(path: string, body: unknown): Observable<T> { return this.wrap(this.http.put<T>(`/api${path}`, body)); }
  delete<T>(path: string): Observable<T> { return this.wrap(this.http.delete<T>(`/api${path}`)); }

  private wrap<T>(req: Observable<T>): Observable<T> {
    return req.pipe(catchError((e: HttpErrorResponse) =>
      throwError(() => new ApiError(e.status, e.error?.code ?? 'error', e.error?.message ?? e.message))));
  }
}
