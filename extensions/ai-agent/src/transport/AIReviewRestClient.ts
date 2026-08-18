export function websocketUrl(baseUrl: string, sessionId: string, after = 0) {
  const url = new URL(baseUrl.replace(/\/$/, '') + `/ws/sessions/${encodeURIComponent(sessionId)}`);
  url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:';
  if (after > 0) url.searchParams.set('after', String(after));
  return url.toString();
}

export class AIReviewRestClient {
  private readonly baseUrl: string;
  private readonly fetcher: typeof fetch;

  constructor(baseUrl = 'http://localhost:8000', fetcher: typeof fetch = fetch) {
    this.baseUrl = baseUrl.replace(/\/$/, '');
    // Native window.fetch throws "Illegal invocation" when invoked as an
    // object method with the client instance as `this`. Keep it lexical.
    this.fetcher = (...args) => fetcher(...args);
  }

  private async request(path: string, body?: unknown, method = 'POST') {
    const response = await this.fetcher(`${this.baseUrl}${path}`, {
      method,
      headers: { 'Content-Type': 'application/json' },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    });
    if (!response.ok) throw new Error(`AI Review request failed (${response.status})`);
    return response.json();
  }

  createSession(studyId: string) {
    return this.request('/sessions', { study_id: studyId });
  }

  stopSession(sessionId: string) {
    return this.request(`/sessions/${encodeURIComponent(sessionId)}/stop`);
  }

  confirmFinding(sessionId: string, findingId: string) {
    return this.request(`/sessions/${encodeURIComponent(sessionId)}/findings/${encodeURIComponent(findingId)}/confirm`);
  }

  rejectFinding(sessionId: string, findingId: string) {
    return this.request(`/sessions/${encodeURIComponent(sessionId)}/findings/${encodeURIComponent(findingId)}/reject`);
  }

  reviewFinding(sessionId: string, findingId: string, note: string) {
    return this.request(`/sessions/${encodeURIComponent(sessionId)}/findings/${encodeURIComponent(findingId)}/review`, { note });
  }

  updateFinding(sessionId: string, findingId: string, patch: { label?: string }) {
    return this.request(`/sessions/${encodeURIComponent(sessionId)}/findings/${encodeURIComponent(findingId)}`, patch, 'PATCH');
  }

  listFindings(sessionId: string) {
    return this.request(`/sessions/${encodeURIComponent(sessionId)}/findings`, undefined, 'GET');
  }
}
