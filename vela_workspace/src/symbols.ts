/** Central Vela instrument catalog. Execution stays BTCUSD. */

export type InstrumentId = 'BTCUSD' | 'XAUUSD' | 'US500' | 'US30';

export type ChartInstrument = {
  id: InstrumentId;
  label: string;
  broker_symbol: string;
  coinbase: string | null;
  binance: string | null;
  vela_symbol: string;
  vela_fallback: string | null;
  execution: boolean;
  brain_execution: boolean;
};

export const DEFAULT_INSTRUMENTS: ChartInstrument[] = [
  {
    id: 'BTCUSD',
    label: 'BTCUSD',
    broker_symbol: 'BTCUSD',
    coinbase: 'BTC-USD',
    binance: 'BTCUSDT',
    vela_symbol: 'BROKER:BTCUSD',
    vela_fallback: 'COINBASE:BTC-USD',
    execution: true,
    brain_execution: true,
  },
  {
    id: 'XAUUSD',
    label: 'XAUUSD',
    broker_symbol: 'XAUUSD',
    coinbase: null,
    binance: null,
    vela_symbol: 'BROKER:XAUUSD',
    vela_fallback: null,
    execution: false,
    brain_execution: false,
  },
  {
    id: 'US500',
    label: 'US500 / S&P 500',
    broker_symbol: 'US500',
    coinbase: null,
    binance: null,
    vela_symbol: 'BROKER:US500',
    vela_fallback: null,
    execution: false,
    brain_execution: false,
  },
  {
    id: 'US30',
    label: 'US30 / Dow Jones',
    broker_symbol: 'US30',
    coinbase: null,
    binance: null,
    vela_symbol: 'BROKER:US30',
    vela_fallback: null,
    execution: false,
    brain_execution: false,
  },
];

export const TIMEFRAMES = ['1', '5', '15', '60', '240', 'D'] as const;

export type ChartSelection = {
  instrument: ChartInstrument;
  timeframe: string;
};

type Listener = (selection: ChartSelection) => void;

class SymbolStore {
  private instruments = DEFAULT_INSTRUMENTS.map((row) => ({ ...row }));
  private current: ChartSelection = { instrument: this.instruments[0]!, timeframe: '1' };
  private listeners = new Set<Listener>();

  list(): ChartInstrument[] {
    return this.instruments.map((row) => ({ ...row }));
  }

  selection(): ChartSelection {
    return { instrument: { ...this.current.instrument }, timeframe: this.current.timeframe };
  }

  subscribe(listener: Listener): () => void {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  replaceCatalog(rows: ChartInstrument[]): void {
    if (!rows.length) return;
    this.instruments = rows.map((row) => ({ ...row }));
    const keep = this.instruments.find((row) => row.id === this.current.instrument.id) || this.instruments[0]!;
    this.current = { instrument: keep, timeframe: this.current.timeframe };
  }

  select(id: string, timeframe?: string): ChartSelection {
    const next = this.instruments.find((row) => row.id === id) || this.instruments[0]!;
    this.current = {
      instrument: next,
      timeframe: timeframe || this.current.timeframe,
    };
    for (const listener of this.listeners) listener(this.selection());
    return this.selection();
  }
}

export const symbolStore = new SymbolStore();
