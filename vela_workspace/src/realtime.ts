/** Push-based live bridge client (SSE). Read-only — never emits trading decisions. */

export type StreamState = 'CONNECTED' | 'RECONNECTING' | 'DISCONNECTED';

export type LiveSnapshot = {
  ok?: boolean;
  type?: string;
  seq?: number;
  server_time?: number;
  symbol?: string;
  quote?: Record<string, unknown> | null;
  quote_error?: string | null;
  quote_age_seconds?: number | null;
  mt5?: Record<string, unknown>;
  health?: Record<string, unknown>;
  market_feed?: {
    status?: Record<string, unknown>;
    market_mid?: number;
    market_received_at?: number;
    order_book?: Record<string, unknown> | null;
    footprint_ok?: boolean;
    flow_delta?: number | null;
  };
  controller?: Record<string, unknown> | null;
  decision?: Record<string, unknown> | null;
  gateway?: { ok?: boolean; health?: Record<string, unknown> };
  basket?: Record<string, unknown> | null;
  basket_error?: string | null;
  execution_events?: Array<Record<string, unknown>>;
  activity?: Array<Record<string, unknown>>;
  freshness?: Record<string, unknown>;
  error?: string;
};

type Handlers = {
  onSnapshot: (snap: LiveSnapshot) => void;
  onQuote?: (snap: LiveSnapshot) => void;
  onHeartbeat?: (snap: LiveSnapshot) => void;
  onState?: (state: StreamState, detail?: string) => void;
  onError?: (message: string) => void;
};

export class LiveBridgeStream {
  private source: EventSource | null = null;
  private readonly url: string;
  private readonly handlers: Handlers;
  private intentionalClose = false;
  private lastSeq = 0;
  private reconnectAttempt = 0;
  private reconnectTimer: number | null = null;
  state: StreamState = 'DISCONNECTED';

  constructor(url: string, handlers: Handlers) {
    this.url = url;
    this.handlers = handlers;
  }

  start(): void {
    this.intentionalClose = false;
    this.open();
  }

  stop(): void {
    this.intentionalClose = true;
    if (this.reconnectTimer != null) {
      window.clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    this.source?.close();
    this.source = null;
    this.setState('DISCONNECTED', 'closed');
  }

  private setState(state: StreamState, detail?: string): void {
    this.state = state;
    this.handlers.onState?.(state, detail);
  }

  private open(): void {
    this.source?.close();
    this.setState(this.reconnectAttempt > 0 ? 'RECONNECTING' : 'RECONNECTING', `attempt_${this.reconnectAttempt}`);
    const source = new EventSource(this.url);
    this.source = source;

    source.addEventListener('open', () => {
      this.reconnectAttempt = 0;
      this.setState('CONNECTED', 'sse_open');
    });

    source.addEventListener('snapshot', (ev) => {
      const snap = this.parse(ev);
      if (!snap) return;
      if (typeof snap.seq === 'number') {
        if (snap.seq <= this.lastSeq) return; // drop duplicates / replays
        this.lastSeq = snap.seq;
      }
      this.setState('CONNECTED', 'snapshot');
      this.handlers.onSnapshot(snap);
    });

    source.addEventListener('quote', (ev) => {
      const snap = this.parse(ev);
      if (!snap) return;
      if (typeof snap.seq === 'number') {
        if (snap.seq <= this.lastSeq) return;
        this.lastSeq = snap.seq;
      }
      this.setState('CONNECTED', 'quote');
      this.handlers.onQuote?.(snap);
    });

    source.addEventListener('heartbeat', (ev) => {
      const snap = this.parse(ev);
      if (!snap) return;
      this.setState('CONNECTED', 'heartbeat');
      this.handlers.onHeartbeat?.(snap);
    });

    source.addEventListener('error', (ev) => {
      const snap = this.parse(ev);
      if (snap?.error) this.handlers.onError?.(String(snap.error));
    });

    source.onerror = () => {
      source.close();
      this.source = null;
      if (this.intentionalClose) {
        this.setState('DISCONNECTED', 'intentional');
        return;
      }
      this.reconnectAttempt += 1;
      this.setState('RECONNECTING', `retry_${this.reconnectAttempt}`);
      const delay = Math.min(8000, 400 + this.reconnectAttempt * 350);
      this.reconnectTimer = window.setTimeout(() => this.open(), delay);
    };
  }

  private parse(ev: Event): LiveSnapshot | null {
    const data = (ev as MessageEvent).data;
    if (typeof data !== 'string' || !data) return null;
    try {
      return JSON.parse(data) as LiveSnapshot;
    } catch {
      this.handlers.onError?.('invalid_sse_json');
      return null;
    }
  }
}
