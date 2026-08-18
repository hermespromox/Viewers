import { AIReviewRestClient, websocketUrl } from '../transport/AIReviewRestClient';
import { mapServerEvent } from '../transport/messageMapping';

describe('backend contract', () => {
  it('uses canonical REST methods and derives the session websocket URL', async () => {
    const fetcher = jest.fn().mockResolvedValue({ ok: true, status: 200, json: async () => ({ id: 's 1' }) });
    const client = new AIReviewRestClient('http://localhost:8000/', fetcher as any);
    await client.createSession('study-1');
    await client.stopSession('s 1');
    await client.confirmFinding('s 1', 'f/1');
    await client.rejectFinding('s 1', 'f/1');
    await client.reviewFinding('s 1', 'f/1', 'reviewed');
    await client.updateFinding('s 1', 'f/1', { label: 'edited' });
    await client.listFindings('s 1');
    expect(fetcher.mock.calls.map(call => [call[0], call[1].method])).toEqual([
      ['http://localhost:8000/sessions', 'POST'],
      ['http://localhost:8000/sessions/s%201/stop', 'POST'],
      ['http://localhost:8000/sessions/s%201/findings/f%2F1/confirm', 'POST'],
      ['http://localhost:8000/sessions/s%201/findings/f%2F1/reject', 'POST'],
      ['http://localhost:8000/sessions/s%201/findings/f%2F1/review', 'POST'],
      ['http://localhost:8000/sessions/s%201/findings/f%2F1', 'PATCH'],
      ['http://localhost:8000/sessions/s%201/findings', 'GET'],
    ]);
    expect(websocketUrl('https://viewer.example/base', 's 1')).toBe('wss://viewer.example/base/ws/sessions/s%201');
  });

  it('maps canonical finding, finish and tool request events', () => {
    expect(mapServerEvent({ type: 'finding.created', data: { finding: { id: 'f1' } } }).kind).toBe('finding');
    expect(mapServerEvent({ type: 'finding.confirmed', data: { finding: { id: 'f1', label: 'complete', status: 'confirmed' } } }))
      .toMatchObject({ kind: 'finding', finding: { id: 'f1', label: 'complete', status: 'confirmed' } });
    expect(mapServerEvent({ type: 'session.finished', data: { summary: 'done' } }).kind).toBe('finished');
    expect(mapServerEvent({ type: 'tool.requested', data: { call_id: 'c1', name: 'goto', arguments: { index: 2 } } }))
      .toMatchObject({ kind: 'tool', callId: 'c1', name: 'goto' });
  });
});
