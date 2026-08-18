import { AIReviewTransport } from '../transport/AIReviewTransport';

class FakeSocket {
  static OPEN = 1;
  readyState = 0;
  sent: string[] = [];
  onopen?: () => void;
  onclose?: () => void;
  onerror?: () => void;
  onmessage?: (event: { data: string }) => void;
  constructor(public url: string) {}
  send(value: string) { this.sent.push(value); }
  close() { this.readyState = 3; this.onclose?.(); }
}

describe('AIReviewTransport', () => {
  it('publishes connection and streaming state and JSON messages', () => {
    const transport = new AIReviewTransport('ws://localhost/ws', FakeSocket as any);
    const states: string[] = [];
    const messages: any[] = [];
    transport.subscribe(snapshot => states.push(snapshot.status));
    transport.onMessage(message => messages.push(message));
    transport.connect();
    const socket = (transport as any).socket as FakeSocket;
    socket.readyState = FakeSocket.OPEN;
    socket.onopen?.();
    transport.send({ type: 'review.start', payload: { studyUID: '1' } });
    socket.onmessage?.({ data: JSON.stringify({ type: 'review.streaming', payload: { text: 'Reviewing' } }) });
    expect(states).toEqual(expect.arrayContaining(['connecting', 'connected', 'streaming']));
    expect(JSON.parse(socket.sent[0])).toEqual({ type: 'review.start', payload: { studyUID: '1' } });
    expect(messages[0].payload.text).toBe('Reviewing');
  });

  it('reports malformed payloads without throwing', () => {
    const transport = new AIReviewTransport('ws://localhost/ws', FakeSocket as any);
    transport.connect();
    const socket = (transport as any).socket as FakeSocket;
    socket.onmessage?.({ data: '{bad' });
    expect(transport.getSnapshot().error).toMatch(/Invalid/);
  });
});
