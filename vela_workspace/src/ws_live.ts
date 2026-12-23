/** Persistent WebSocket live feed + measured latency stages (read-only). */

export type StreamState = 'CONNECTED' | 'RECONNECTING' | 'DISCONNECTED';

export type LatencySummary = {
  n: number;
  avg_ms: number | null;
  p95_ms: number | null;
  p99_ms: number | null;
  max_ms: number | null;
  last_ms: number | null;
};

type QuoteMsg = {
  t?: string;
  seq?: number;
  b?: number;
  a?: number;
  s?: number;
  l?: number;
  fresh_s?: number;
  ws_tx_wall?: number;
  ts?: {
    mkt_wall?: number | null;
    py_rx_wall?: number;
    py_done_wall?: number;
    ws_tx_wall?: number;
  };
  latency?: {
    stages_ms?: Record<string, LatencySummary>;
    notes?: string[];
  };
};

type Handlers = {
  onQuote: (msg: QuoteMsg, meta: { browserRxPerf: number; uiPaintMs: number }) => void;
  onSnapshot?: (msg: Record<string, unknown>) => void;
  onState?: (state: StreamState, detail?: string) => void;
  onLatency?: (stages: Record<string, LatencySummary>, clockOffsetMs: number | null) => void;
  onError?: (message: string) => void;
};

class Rolling {
  private readonly values: number[] = [];
  constructor(private readonly cap = 400) {}
  add(v: number): void {
    if (!Number.isFinite(v) || v < -1e6 || v > 1e6) return;
    this.values.push(v);
    if (this.values.length > this.cap) this.values.shift();
  }
  summary(): LatencySummary {
    if (!this.values.length) {
      return { n: 0, avg_ms: null, p95_ms: null, p99_ms: null, max_ms: null, last_ms: null };
    }
    const ordered = [...this.values].sort((a, b) => a - b);
    const n = ordered.length;
    const avg = ordered.reduce((s, x) => s + x, 0) / n;
    return {
      n,
      avg_ms: Math.round(avg * 1000) / 1000,
      p95_ms: Math.round(ordered[Math.min(n - 1, Math.floor(n * 0.95))]! * 1000) / 1000,
      p99_ms: Math.round(ordered[Math.min(n - 1, Math.floor(n * 0.99))]! * 1000) / 1000,
      max_ms: Math.round(ordered[n - 1]! * 1000) / 1000,
      last_ms: Math.round(this.values[this.values.length - 1]! * 1000) / 1000,
    };
  }
}

export class UltraLiveSocket {
  private ws: WebSocket | null = null;
  private readonly url: string;
  private readonly handlers: Handlers;
  private intentionalClose = false;
  private reconnectAttempt = 0;
  private reconnectTimer: number | null = null;
  private pingTimer: number | null = null;
  private lastSeq = 0;
  private clockOffsetMs: number | null = null; // server_wall - Date.now(), estimated via RTT/2
  private readonly stageWsToBrowser = new Rolling();
  private readonly stageUiPaint = new Rolling();
  private serverStages: Record<string, LatencySummary> = {};
  state: StreamState = 'DISCONNECTED';
  staleMs = 0;
  lastQuoteAt = 0;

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
    if (this.reconnectTimer != null) window.clearTimeout(this.reconnectTimer);
    if (this.pingTimer != null) window.clearInterval(this.pingTimer);
    this.ws?.close();
    this.ws = null;
    this.setState('DISCONNECTED', 'closed');
  }

  metrics(): Record<string, LatencySummary> {
    return {
      ...this.serverStages,
      ws_tx_to_browser_rx: this.stageWsToBrowser.summary(),
      browser_rx_to_ui_paint: this.stageUiPaint.summary(),
    };
  }

  clockOffset(): number | null {
    return this.clockOffsetMs;
  }

  private setState(state: StreamState, detail?: string): void {
    this.state = state;
    this.handlers.onState?.(state, detail);
  }

  private open(): void {
    this.ws?.close();
    this.setState('RECONNECTING', `attempt_${this.reconnectAttempt}`);
    const ws = new WebSocket(this.url);
    this.ws = ws;

    ws.addEventListener('open', () => {
      this.reconnectAttempt = 0;
      this.setState('CONNECTED', 'ws_open');
      if (this.pingTimer != null) window.clearInterval(this.pingTimer);
      this.pingTimer = window.setInterval(() => this.sendPing(), 2000);
      this.sendPing();
    });

    ws.addEventListener('message', (ev) => {
      const browserRxPerf = performance.now();
      const browserRxWall = Date.now() / 1000;
      let msg: Record<string, unknown>;
      try {
        msg = JSON.parse(String(ev.data)) as Record<string, unknown>;
      } catch {
        this.handlers.onError?.('invalid_ws_json');
        return;
      }
      const kind = String(msg.t || msg.type || '');
      if (kind === 'hello') {
        if (typeof msg.server_wall === 'number') {
          this.clockOffsetMs = (msg.server_wall as number) * 1000 - Date.now();
        }
        return;
      }
      if (kind === 'pong') {
        const t0 = Number(msg.client_t0);
        const serverWall = Number(msg.server_wall);
        if (Number.isFinite(t0) && Number.isFinite(serverWall)) {
          const t1 = performance.now();
          const rtt = t1 - t0;
          // Approximate one-way; wall clock offset uses server_wall - local mid-RTT.
          const localMid = Date.now() / 1000 - rtt / 2000;
          this.clockOffsetMs = (serverWall - localMid) * 1000;
        }
        return;
      }
      if (kind === 'lat') {
        const stages = (msg as QuoteMsg).latency?.stages_ms;
        if (stages) {
          this.serverStages = stages;
          this.handlers.onLatency?.(this.metrics(), this.clockOffsetMs);
        }
        return;
      }
      if (kind === 'q' || kind === 'quote') {
        const seq = Number(msg.seq || 0);
        if (seq && seq <= this.lastSeq) return;
        if (seq) this.lastSeq = seq;
        const wsTx = Number((msg as QuoteMsg).ws_tx_wall ?? (msg as QuoteMsg).ts?.ws_tx_wall);
        if (Number.isFinite(wsTx) && this.clockOffsetMs != null) {
          // Convert server wall to local wall using measured offset, then to elapsed ms.
          const localRx = browserRxWall;
          const serverTxAsLocal = wsTx - this.clockOffsetMs / 1000;
          this.stageWsToBrowser.add((localRx - serverTxAsLocal) * 1000);
        }
        // Optional inline latency (legacy); prefer separate `lat` frames.
        if ((msg as QuoteMsg).latency?.stages_ms) {
          this.serverStages = (msg as QuoteMsg).latency!.stages_ms!;
        }
        this.lastQuoteAt = browserRxPerf;
        const paintStart = performance.now();
        this.handlers.onQuote(msg as QuoteMsg, { browserRxPerf, uiPaintMs: 0 });
        const paintMs = performance.now() - paintStart;
        this.stageUiPaint.add(paintMs);
        this.handlers.onLatency?.(this.metrics(), this.clockOffsetMs);
        this.setState('CONNECTED', 'quote');
        return;
      }
      if (kind === 'snapshot') {
        this.handlers.onSnapshot?.(msg);
      }
    });

    ws.addEventListener('close', () => {
      this.ws = null;
      if (this.pingTimer != null) {
        window.clearInterval(this.pingTimer);
        this.pingTimer = null;
      }
      if (this.intentionalClose) {
        this.setState('DISCONNECTED', 'intentional');
        return;
      }
      this.reconnectAttempt += 1;
      this.setState('RECONNECTING', `retry_${this.reconnectAttempt}`);
      const delay = Math.min(5000, 200 + this.reconnectAttempt * 200);
      this.reconnectTimer = window.setTimeout(() => this.open(), delay);
    });

    ws.addEventListener('error', () => {
      this.handlers.onError?.('ws_error');
    });
  }

  private sendPing(): void {
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN) return;
    this.ws.send(JSON.stringify({ t: 'ping', t0: performance.now() }));
    if (this.lastQuoteAt > 0) {
      this.staleMs = performance.now() - this.lastQuoteAt;
    }
  }
}
