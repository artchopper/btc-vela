/** Vela DataProvider backed by the local read-only MT5 bridge. */
import type { DataProvider, OHLCV, SymbolDescriptor, SymbolInfo } from '@luxalgo/vela';
import { symbolStore } from './symbols';

const TIMEFRAMES = new Set(['1', '3', '5', '15', '30', '60', '240', 'D', '1m', '5m', '15m', '1h', '4h', '1d']);

function bridgeBase(): string {
  return '/bridge';
}

async function fetchJson(url: string): Promise<Record<string, unknown>> {
  const response = await fetch(url, { cache: 'no-store' });
  if (!response.ok) throw new Error(`${url}: HTTP ${response.status}`);
  return (await response.json()) as Record<string, unknown>;
}

export class BrokerMt5Provider implements DataProvider {
  info() {
    return {
      name: 'broker',
      displayName: 'MT5 Broker',
      capabilities: { enumerate: true, stream: true, symbolInfo: true },
    };
  }

  async listSymbols(): Promise<SymbolDescriptor[]> {
    return symbolStore.list().map((row) => ({
      ticker: row.broker_symbol,
      description: row.label,
      type: row.id === 'BTCUSD' ? 'crypto' : row.id === 'XAUUSD' ? 'commodity' : 'index',
      prefix: 'BROKER',
    }));
  }

  async getSymbolInfo(ticker: string): Promise<SymbolInfo | undefined> {
    try {
      const payload = await fetchJson(`${bridgeBase()}/symbol?symbol=${encodeURIComponent(ticker)}`);
      return {
        ticker,
        description: String(payload.symbol || ticker),
        timezone: 'Etc/UTC',
        session: ticker.toUpperCase().includes('BTC') ? '24x7' : '0930-1600',
      };
    } catch {
      return { ticker, description: ticker, timezone: 'Etc/UTC' };
    }
  }

  async getBars(ticker: string, timeframe: string, range: { limit?: number }): Promise<OHLCV[]> {
    if (!TIMEFRAMES.has(timeframe) && !TIMEFRAMES.has(timeframe.toLowerCase())) return [];
    const limit = Math.max(2, Math.min(Number(range.limit || 500), 1500));
    const payload = await fetchJson(
      `${bridgeBase()}/bars?symbol=${encodeURIComponent(ticker)}&timeframe=${encodeURIComponent(timeframe)}&limit=${limit}`,
    );
    const rows = Array.isArray(payload.bars) ? payload.bars as Array<Record<string, unknown>> : [];
    const bars: OHLCV[] = [];
    for (const row of rows) {
      const time = Number(row.time);
      const open = Number(row.open);
      const high = Number(row.high);
      const low = Number(row.low);
      const close = Number(row.close);
      if (![time, open, high, low, close].every(Number.isFinite)) continue;
      bars.push({
        time,
        open,
        high,
        low,
        close,
        volume: Number(row.volume) || 0,
      });
    }
    bars.sort((a, b) => a.time - b.time);
    return bars.filter((bar, index) => index === 0 || bar.time !== bars[index - 1]!.time);
  }

  subscribe(ticker: string, timeframe: string, onBar: (bar: OHLCV) => void) {
    let stopped = false;
    const tick = async () => {
      if (stopped) return;
      try {
        const bars = await this.getBars(ticker, timeframe, { limit: 2 });
        const last = bars[bars.length - 1];
        if (last) onBar(last);
      } catch {
        /* chart keeps the last painted broker bar */
      }
    };
    void tick();
    const timer = window.setInterval(() => { void tick(); }, 2000);
    return () => {
      stopped = true;
      window.clearInterval(timer);
    };
  }
}
