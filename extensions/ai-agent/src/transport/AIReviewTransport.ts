export type TransportStatus = 'disconnected' | 'connecting' | 'connected' | 'streaming' | 'error';
export interface TransportSnapshot { status: TransportStatus; error?: string; lastMessage?: any }

type SocketLike = WebSocket;
type SocketConstructor = new (url: string) => SocketLike;

export class AIReviewTransport {
  private readonly url: string;
  private readonly Socket: SocketConstructor;
  private socket?: SocketLike;
  private snapshot: TransportSnapshot = { status: 'disconnected' };
  private listeners = new Set<(snapshot: TransportSnapshot) => void>();
  private messageListeners = new Set<(message: any) => void>();

  constructor(url: string, Socket: SocketConstructor = WebSocket) {
    this.url = url;
    this.Socket = Socket;
  }

  getSnapshot = () => this.snapshot;

  subscribe = (listener: (snapshot: TransportSnapshot) => void) => {
    this.listeners.add(listener);
    listener(this.snapshot);
    return () => this.listeners.delete(listener);
  };

  onMessage = (listener: (message: any) => void) => {
    this.messageListeners.add(listener);
    return () => this.messageListeners.delete(listener);
  };

  private update(patch: Partial<TransportSnapshot>) {
    this.snapshot = { ...this.snapshot, ...patch };
    this.listeners.forEach(listener => listener(this.snapshot));
  }

  connect(): Promise<void> {
    if (this.socket && this.socket.readyState === 1) {
      return Promise.resolve();
    }
    if (this.socket && this.socket.readyState === 0) {
      return new Promise((resolve, reject) => {
        this.socket!.addEventListener?.('open', () => resolve(), { once: true });
        this.socket!.addEventListener?.('error', () => reject(new Error('WebSocket connection failed')), { once: true });
      });
    }
    this.update({ status: 'connecting', error: undefined });
    this.socket = new this.Socket(this.url);
    return new Promise((resolve, reject) => {
      this.socket!.onopen = () => {
        this.update({ status: 'connected', error: undefined });
        resolve();
      };
      this.socket!.onclose = () => this.update({ status: 'disconnected' });
      this.socket!.onerror = () => {
        this.update({ status: 'error', error: 'WebSocket connection failed' });
        reject(new Error('WebSocket connection failed'));
      };
      this.socket!.onmessage = event => this.handleMessage(event);
    });
  }

  private handleMessage(event: MessageEvent | { data: any }) {
      try {
        const message = JSON.parse(String(event.data));
        const streaming = message.type === 'tool.requested' || message.type === 'review.streaming';
        const complete = message.type === 'session.finished' || message.type === 'session.failed';
        this.update({ status: complete ? 'connected' : streaming ? 'streaming' : this.snapshot.status, lastMessage: message });
        this.messageListeners.forEach(listener => listener(message));
      } catch (_error) {
        this.update({ status: 'error', error: 'Invalid JSON received from AI Review service' });
      }
  }

  send(message: any) {
    if (!this.socket || this.socket.readyState !== 1) {
      throw new Error('AI Review WebSocket is not connected');
    }
    this.socket.send(JSON.stringify(message));
  }

  stop(reviewId?: string) {
    this.send({ type: 'review.stop', payload: { reviewId } });
    this.update({ status: 'connected' });
  }

  disconnect() {
    this.socket?.close();
    this.socket = undefined;
    this.update({ status: 'disconnected' });
  }
}
