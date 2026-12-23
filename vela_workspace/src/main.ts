

import type { OHLCV } from '@luxalgo/vela';

import { CoinbaseProvider } from '@luxalgo/vela/providers/coinbase';

import { BinanceProvider } from '@luxalgo/vela/providers/binance';

import { BrokerMt5Provider } from './broker_provider';

import { symbolStore, TIMEFRAMES, type ChartSelection } from './symbols';

import type { VelaWorkspace as VelaWorkspaceType } from '@luxalgo/vela/workspace';

import {

  ingestBasket,

  ingestLink,

  ingestSpreadRisk,

} from './notifications';

import { LiveBridgeStream, type LiveSnapshot, type StreamState } from './realtime';

import { UltraLiveSocket } from './ws_live';

import './atmosphere';

import './style.css';



const BRIDGE = '/bridge';

const EXEC = '/exec';


const SPREAD_GATE_USD = 25;

const $ = (id: string) => document.getElementById(id)!;



type ExecPhase = 'queued' | 'received' | 'order_sent' | 'filled' | 'rejected' | 'other';



type ActivityEvent = {

  event_id?: string;

  side?: string;

  symbol?: string;

  price?: number;

  event_time?: number;

  received_at?: number;

  status?: string;

};



type FlowLevel = { price?: number; buyVolume?: number; sellVolume?: number };

type FlowBar = { openTime?: number; levels?: FlowLevel[] };



let quoteSeen = false;

let tapeSeen = false;

let flowHasData = false;

let pinnedEventId = '';

let localSignalAt = 0;

let pipelineStatusLine = 'No Vela signal sent';

let reportedPipeline = '';

let linkSig = '';

let flowSig = '';

const diagLines: string[] = [];



function setText(id: string, value: string): void {

  const node = document.getElementById(id);

  if (node) node.textContent = value;
  const mirrorIds: Record<string, string> = { 'queue-live': 'top-queue' };
  const mirrorId = mirrorIds[id];
  if (mirrorId) {
    const mirror = document.getElementById(mirrorId);
    if (mirror) {
      mirror.textContent = value;
      const n = Number(value);
      mirror.className = !Number.isFinite(n) ? 'is-neutral' : n > 0 ? 'is-warn' : 'is-good';
    }
  }

}



function dash(value: unknown): string {

  if (value == null || value === '') return '\u2014';

  return String(value);

}



function fmtQty(value: number): string {

  if (!Number.isFinite(value)) return '\u2014';

  const rounded = Math.round(value * 10) / 10;

  return Number.isInteger(rounded) ? String(rounded) : rounded.toFixed(1);

}



function fmtAge(receivedAt: unknown): string {

  const stamp = Number(receivedAt);

  if (!Number.isFinite(stamp) || stamp <= 0) return '\u2014';

  const age = Math.max(0, Date.now() / 1000 - stamp);

  return `${age.toFixed(1)}s`;

}



function formatUptime(seconds: unknown): string {

  if (typeof seconds !== 'number' || !Number.isFinite(seconds)) return '\u2014';

  const total = Math.max(0, Math.floor(seconds));

  const hours = Math.floor(total / 3600);

  const minutes = Math.floor((total % 3600) / 60);

  const remain = total % 60;

  return [hours, minutes, remain].map(part => String(part).padStart(2, '0')).join(':');

}



function labelize(value: unknown): string {

  if (value == null || value === '') return '\u2014';

  return String(value).replaceAll('_', ' ').toUpperCase();

}



function directiveLabel(side: string): string {

  switch (side) {

    case 'BUY':

    case 'SELL':

      return side;

    case 'GRID_BUY':

      return 'GRID BUY';

    case 'GRID_SELL':

      return 'GRID SELL';

    case 'EXIT_LONG':

      return 'EXIT LONG';

    case 'EXIT_SHORT':

      return 'EXIT SHORT';

    default:

      return side ? side.replaceAll('_', ' ') : 'STANDBY';

  }

}



function directiveClass(side: string): string {

  switch (side) {

    case 'BUY':

    case 'GRID_BUY':

      return 'directive buy';

    case 'SELL':

    case 'GRID_SELL':

      return 'directive sell';

    case 'EXIT_LONG':

    case 'EXIT_SHORT':

      return 'directive exit';

    default:

      return 'directive standby';

  }

}



function pipelineLabel(status: string): string {

  const phase = phaseOf(status);

  switch (phase) {

    case 'queued':

      return 'GATEWAY RECEIVED';

    case 'received':

      return 'MT5 RECEIVED';

    case 'order_sent':

      return 'ORDER SENT';

    case 'filled':

      return 'FILLED';

    case 'rejected': {

      const upper = status.toUpperCase();

      const reason = upper.startsWith('REJECTED:') ? status.slice(status.indexOf(':') + 1).trim() : '';

      return reason ? `REJECTED: ${reason}` : 'REJECTED';

    }

    case 'other':

      return status.replaceAll('_', ' ');

    default: {

      const exhaustive: never = phase;

      return exhaustive;

    }

  }

}



const ASSESSMENT_LABELS: Record<string, string> = {

  WAITING: 'WAITING',

  REVERSAL_POSSIBLE: 'REVERSAL POSSIBLE',

  TREND_CONTINUATION: 'TREND CONTINUATION',

  THESIS_INVALIDATED: 'THESIS INVALIDATED',

};



function paintAssessment(code: string): void {

  const node = document.getElementById('basket-assess');

  if (!node) return;

  const label = ASSESSMENT_LABELS[code] ?? 'WAITING';

  node.textContent = label;

  const tone = code === 'TREND_CONTINUATION' || code === 'THESIS_INVALIDATED'

    ? 'warn'

    : code === 'REVERSAL_POSSIBLE'

      ? 'good'

      : '';

  node.className = tone ? `ops-assess ${tone}` : 'ops-assess';

}



function phaseOf(status: string): ExecPhase {

  const text = status.toUpperCase();

  if (

    text.startsWith('REJECTED:') ||

    text.includes('REJECT') ||

    text.includes('FAIL') ||

    text.includes('STALE') ||

    text.includes('INVALID') ||

    text.includes('UNAVAILABLE') ||

    text === 'ALREADY_IN_POSITION' ||

    text === 'PARTIAL_CLOSE' ||

    text.includes('PRICE_MOVED') ||

    text.includes('NO_QUOTE') ||

    text.includes('BASKET_STOP') ||

    text.includes('OPPOSITE_CLOSE') ||

    text.includes('DUPLICATE')

  ) {

    return 'rejected';

  }

  if (text === 'FILLED' || text.endsWith('_FILLED')) return 'filled';

  if (text.includes('ORDER_SENT') || text.includes('STACK_ORDER_SENT') || text.endsWith('_SENT')) return 'order_sent';

  if (text === 'RECEIVED' || text === 'ACKNOWLEDGED' || text.includes('ACK')) return 'received';

  if (text === 'QUEUED' || text.includes('QUEUE')) return 'queued';

  return 'other';

}



function writePrice(id: 'bid' | 'ask', value: string): void {

  const node = document.getElementById(id);

  if (node) {

    node.textContent = value;

    node.dataset.px = value;

  }

}



function writeLivePrice(value: string): void {

  const node = document.getElementById('live-price');

  if (!node) return;

  const previous = node.dataset.px ?? '';

  node.textContent = value;

  if (previous && previous !== value) {

    const up = Number(value) > Number(previous);

    node.classList.remove('tick-up', 'tick-dn');

    void node.offsetWidth;

    node.classList.add(up ? 'tick-up' : 'tick-dn');

  }

  node.dataset.px = value;

  setText('mid', value);

}



function paintSignal(side: string, price: number, at: number, eventId: string): void {

  if (eventId) pinnedEventId = eventId;

  if (at > localSignalAt) localSignalAt = at;

  const node = document.getElementById('last-directive');

  if (node) {

    node.textContent = directiveLabel(side);

    node.className = directiveClass(side);

  }

  setText('last-signal-px', price > 0 ? price.toFixed(2) : '\u2014');

  syncMirrors();

}



function reportPipeline(id: string, side: string, eventTime: number, price: number, stage: string, reason = ''): void {

  const reasonText = reason ? ` reason=${reason}` : '';

  const line = `id=${id} side=${side} time=${eventTime} price=${price} stage=${stage}${reasonText}`;

  if (line === reportedPipeline) return;

  reportedPipeline = line;

  pipelineStatusLine = reason ? `${stage} ${reason}` : stage;

  setText('signal-status', `${pipelineStatusLine} · ${id}`);

  const radar = document.getElementById('chart-action-feed');

  if (radar) {

    const summary = radar.querySelector('[data-radar-summary]');

    const sub = radar.querySelector('[data-radar-sub]');

    const execute = radar.querySelector('[data-radar-step="execute"]');

    const executeSmall = execute?.querySelector('small');

    const phase = phaseOf(stage);

    if (phase === 'queued') {

      if (summary) summary.textContent = 'TRADE 1/3 · GATEWAY QUEUED';

      if (sub) sub.textContent = side + ' REQUEST ACCEPTED BY GATEWAY';

      if (executeSmall) executeSmall.textContent = '01/03 · QUEUED';

      execute?.classList.remove('is-done','is-active','is-blocked','is-locked','is-armed');

      execute?.classList.add('is-active');

    } else if (phase === 'received' || phase === 'order_sent') {

      if (summary) summary.textContent = phase === 'received' ? 'TRADE 2/3 · MT5 RECEIVED' : 'TRADE 2/3 · ORDER SENT';

      if (sub) sub.textContent = 'WAITING FOR BROKER FILL CONFIRMATION';

      if (executeSmall) executeSmall.textContent = phase === 'received' ? '02/03 · MT5 RECEIVED' : '02/03 · ORDER SENT';

      execute?.classList.remove('is-done','is-active','is-blocked','is-locked','is-armed');

      execute?.classList.add('is-active');

    } else if (phase === 'filled') {

      if (summary) summary.textContent = 'TRADE 3/3 · FILLED';

      if (sub) sub.textContent = 'BROKER EXECUTION CONFIRMED';

      if (executeSmall) executeSmall.textContent = '03/03 · FILLED';

      execute?.classList.remove('is-active','is-blocked','is-locked','is-armed','is-done');

      execute?.classList.add('is-done');

    } else if (phase === 'rejected') {

      if (summary) summary.textContent = 'TRADE BLOCKED · NO FILL';

      if (sub) sub.textContent = reason || stage;

      if (executeSmall) executeSmall.textContent = 'BLOCKED · ' + (reason || stage).replaceAll('_',' ').slice(0,42);

      execute?.classList.remove('is-active','is-done','is-blocked','is-locked','is-armed');

      execute?.classList.add('is-blocked');

    }

  }

  pushDiag(line);

}



function pushDiag(message: string): void {

  const line = `${new Date().toLocaleTimeString()}  ${message}`;

  if (diagLines[0] === line) return;

  diagLines.unshift(line);

  if (diagLines.length > 6) diagLines.pop();

  const host = document.getElementById('diag-log');

  if (!host) return;

  host.replaceChildren();

  for (const text of diagLines) {

    const row = document.createElement('div');

    row.textContent = text;

    host.append(row);

  }

}



function setStatus(id: string, text: string, ok: boolean | null): void {

  const node = document.getElementById(id);

  if (!node) return;

  node.textContent = text;
  if (ok === true) node.className = 'good';
  else if (ok === false) node.className = 'warn';
  else node.className = '';

  const mirrorIds: Record<string, string> = {
    'ea-status': 'top-ea',
    'gateway-status': 'top-gateway',
    'brain-controller': 'top-brain',
    'mt5-status': 'top-mt5',
    'exchange-status': 'top-feed',
  };
  const mirrorId = mirrorIds[id];
  if (mirrorId) {
    const mirror = document.getElementById(mirrorId);
    if (mirror) {
      mirror.textContent = text;
      mirror.className = ok === true ? 'is-good' : ok === false ? 'is-bad' : 'is-neutral';
      const stamp = document.getElementById('top-health-updated');
      if (stamp) stamp.textContent = 'UPDATED ' + new Date().toLocaleTimeString();
    }
  }

}



function noteLink(bridgeOk: boolean, gatewayOk: boolean, ea: boolean | null, queue: number | null): void {

  const signature = `${bridgeOk}|${gatewayOk}|${ea}|${queue}`;

  if (signature === linkSig) return;

  linkSig = signature;

  const eaText = ea == null ? 'EA unknown' : ea ? 'EA heartbeat fresh' : 'EA heartbeat missing';

  const queueText = queue == null ? 'queue unknown' : `queue ${queue}`;

  pushDiag(

    `Bridge ${bridgeOk ? 'ok' : 'down'} \u00b7 Gateway ${gatewayOk ? 'ok' : 'down'} \u00b7 ${eaText} \u00b7 ${queueText}`,

  );

  ingestLink({ bridgeOk, gatewayOk, eaConnected: ea });

}



function paintBrokerIdentity(
  discovery: Record<string, unknown> | null,
): void {

  const rows = Array.isArray(discovery?.results)
    ? (discovery.results as Array<Record<string, unknown>>)
    : [];
  const demos = rows.filter(row => row.connected === true && row.account_type === 'DEMO');
  const names = [...new Set(demos.map(row => {
    const company = String(row.broker_company || '').trim();
    const server = String(row.broker_server || '').trim();
    return (company || server).replace(/\s+(ltd\.?|limited|inc\.?|llc)$/i, '').trim();
  }).filter(Boolean))];
  const servers = [...new Set(demos.map(row => String(row.broker_server || '').trim()).filter(Boolean))];

  // Discovery is authoritative. Never show stale identity from a different broker bridge.
  const label = discovery?.ok === true
    ? (names.length > 1 ? 'MULTI-BROKER' : names[0] || 'NO BROKER CONNECTED')
    : 'DISCOVERY OFFLINE';
  const status = discovery?.ok === true
    ? (servers.length ? servers.join(' · ') : 'NO DEMO TERMINAL CONNECTED')
    : 'WAITING FOR BROKER SCAN';

  setText('broker-name', label.toUpperCase());
  setText('broker-status', status);

  const footer = document.getElementById('foot-meta');
  if (footer) footer.textContent = discovery?.ok === true
    ? `${demos.length} DEMO TERMINAL(S) DETECTED · READ-ONLY DISCOVERY · EXECUTION ROUTING LOCKED`
    : 'MT5 AUTO-DETECTION UNAVAILABLE · EXECUTION ROUTING LOCKED';

}



let brokerDiscoveryCache: Record<string, unknown> | null = null;

let brokerDiscoveryAt = 0;

let brokerDiscoveryPending: Promise<Record<string, unknown> | null> | null = null;



async function fetchBrokerDiscovery(): Promise<Record<string, unknown> | null> {

  if (brokerDiscoveryCache && Date.now() - brokerDiscoveryAt < 15000) {

    return brokerDiscoveryCache;

  }

  if (brokerDiscoveryPending) return brokerDiscoveryPending;

  brokerDiscoveryPending = (async () => {

    try {

      const response = await fetch(`${BRIDGE}/brokers`, { cache: 'no-store' });

      if (!response.ok) return null;

      const payload = (await response.json()) as Record<string, unknown>;

      brokerDiscoveryCache = payload;

      brokerDiscoveryAt = Date.now();

      return payload;

    } catch {

      return null;

    } finally {

      brokerDiscoveryPending = null;

    }

  })();

  return brokerDiscoveryPending;

}



function paintDetectedBrokers(payload: Record<string, unknown> | null): void {

  const node = document.getElementById('broker-detected-list');

  if (!node) return;

  const rows = Array.isArray(payload?.results) ? payload.results as Array<Record<string, unknown>> : [];

  const detected = rows

    .filter(row => row.connected === true && row.account_type === 'DEMO')

    .map(row => String(row.broker_company || row.broker_server || 'MT5').replace(/\s+(ltd\.?|limited|inc\.?|llc)$/i, '').trim())

    .filter(Boolean);

  const unique = [...new Set(detected)];

  node.textContent = payload?.ok === true

    ? (unique.length ? 'FOUND: ' + unique.join(' · ') : 'NO DEMO TERMINAL FOUND')

    : 'DISCOVERY OFFLINE';

  node.setAttribute('title', 'Read-only terminal discovery. Execution selection is disabled.');

}



async function fetchExecHealth(path: string = EXEC): Promise<Record<string, unknown> | null> {

  try {

    const response = await fetch(`${path}/health`, {


      cache: 'no-store',

    });

    if (!response.ok) return null;

    return (await response.json()) as Record<string, unknown>;

  } catch {

    return null;

  }

}



function brokerBridgeBase(discovery: Record<string, unknown> | null): string | null {

  const rows = Array.isArray(discovery?.results)
    ? discovery.results as Array<Record<string, unknown>>
    : [];
  const demos = rows.filter(row => row.connected === true && row.account_type === 'DEMO');
  if (demos.length !== 1) return null;

  const path = String(demos[0].terminal_path || '').toLowerCase();
  if (path.includes('tickmill')) return '/tickmill-bridge';
  if (path.includes('pu prime') || path.includes('puprime')) return BRIDGE;
  return null;

}



async function fetchHealthAt(base: string): Promise<Record<string, unknown> | null> {

  try {

    return (await json(`${base}/health`)) as Record<string, unknown>;

  } catch {

    return null;

  }

}



async function fetchQuoteAt(base: string): Promise<Record<string, unknown> | null> {

  try {

    const data = (await json(`${base}/quote`)) as Record<string, unknown>;

    if (!data.ok || !data.quote) return null;

    return data;

  } catch {

    return null;

  }

}



async function fetchBridgeHealth(): Promise<Record<string, unknown> | null> {

  return fetchHealthAt(BRIDGE);

}



async function fetchBridgeQuote(): Promise<Record<string, unknown> | null> {

  return fetchQuoteAt(BRIDGE);

}



function noteFlow(state: string): void {

  if (state === flowSig) return;

  flowSig = state;

  pushDiag(state);

}



async function json(url: string) {

  const response = await fetch(url, { cache: 'no-store' });

  if (!response.ok) throw new Error(`${url}: HTTP ${response.status}`);

  return response.json();

}



const terminalThemeConfig = {

  colors: {

    background: '#090e16',

    text: '#e7edf7',

    grid: 'rgba(124, 151, 187, 0.13)',

    border: 'rgba(124, 151, 187, 0.24)',

    up: '#20c997',

    down: '#f05d6f',

    accent: '#46b9ff',

  },

  accent: '#46b9ff',

  radius: 'sm',

  font: 'Sora, "Segoe UI", system-ui, sans-serif',

} as const;



let ws: VelaWorkspaceType;

let chart: VelaWorkspaceType['chart'];



function afterLayout(): Promise<void> {

  return new Promise(resolve => {

    requestAnimationFrame(() => requestAnimationFrame(() => resolve()));

  });

}



function whenSized(el: HTMLElement, min = 32): Promise<void> {

  if (el.clientWidth >= min && el.clientHeight >= min) return Promise.resolve();

  return new Promise(resolve => {

    let settled = false;

    const finish = (): void => {

      if (settled) return;

      settled = true;

      ro.disconnect();

      resolve();

    };

    const ro = new ResizeObserver(() => {

      if (el.clientWidth >= min && el.clientHeight >= min) finish();

    });

    ro.observe(el);

    // Never block chart boot forever on collapsed / zero viewports.

    window.setTimeout(finish, 2500);

  });

}



function bindChartResize(host: HTMLElement): void {

  let frame = 0;

  const kick = (): void => {

    cancelAnimationFrame(frame);

    frame = requestAnimationFrame(() => {

      try {

        ws.resize();

      } catch {

        /* workspace not ready */

      }

    });

  };

  const ro = new ResizeObserver(() => kick());

  ro.observe(host);

  window.addEventListener('resize', kick, { passive: true });

  kick();

}



function syncPositionRailChrome(): void {
  const rail = document.getElementById('position-rail');
  const sideRaw = (document.getElementById('basket-side')?.textContent || '').toUpperCase();
  let sideTone = 'flat';
  if (sideRaw.includes('BUY') || sideRaw.includes('LONG')) sideTone = 'buy';
  else if (sideRaw.includes('SELL') || sideRaw.includes('SHORT')) sideTone = 'sell';
  if (rail) rail.dataset.side = sideTone;

  const plText = document.getElementById('basket-pl')?.textContent || '';
  const match = plText.replace(/,/g, '').match(/[+-]?\d+(?:\.\d+)?/);
  const pl = match ? Number(match[0]) : Number.NaN;
  const tone = !Number.isFinite(pl) ? 'flat' : pl > 0 ? 'up' : pl < 0 ? 'down' : 'flat';

  // Keep every visible P/L readout synchronized with the live basket result.
  document.querySelectorAll<HTMLElement>('#basket-pl, .mirror-basket-pl, .position-rail__pl').forEach(node => {
    node.dataset.pl = tone;
    node.classList.toggle('pl-positive', tone === 'up');
    node.classList.toggle('pl-negative', tone === 'down');
    node.classList.toggle('pl-neutral', tone === 'flat');
    node.setAttribute('aria-live', 'polite');
  });
  if (rail) rail.dataset.pl = tone;
}



function syncMirrors(): void {

  const pairs: Array<[string, string]> = [

    ['last-signal-px', '.mirror-px'],

    ['last-signal-state', '.mirror-signal-state'],

    ['basket-assess', '.mirror-assess'],

    ['basket-side', '.mirror-basket-side'],

    ['basket-positions', '.mirror-basket-positions'],

    ['basket-avg', '.mirror-basket-avg'],

    ['basket-target', '.mirror-basket-target'],

    ['basket-pl', '.mirror-basket-pl'],

    ['basket-unit-status', '.mirror-basket-unit-status'],

    ['exec-queued', '.mirror-queued'],

    ['exec-acked', '.mirror-acked'],

    ['exec-sent', '.mirror-sent'],

    ['exec-filled', '.mirror-filled'],

    ['exec-rejected', '.mirror-rejected'],

  ];

  for (const [id, selector] of pairs) {

    const source = document.getElementById(id);

    const value = source?.textContent ?? '\u2014';

    document.querySelectorAll(selector).forEach(node => {

      node.textContent = value;

    });

  }

  syncPositionRailChrome();

  const directive = document.getElementById('last-directive');

  document.querySelectorAll('.mirror-directive').forEach(node => {

    node.textContent = directive?.textContent ?? 'STANDBY';

  });

}



async function bootVela() {

  const [{ checkTheme, createTheme }, { VelaWorkspace }] = await Promise.all([

    import('@luxalgo/vela'),

    import('@luxalgo/vela/workspace'),

  ]);

  const themeProblems = checkTheme(terminalThemeConfig);

  if (themeProblems.length) console.warn(themeProblems);

  const terminalTheme = createTheme(terminalThemeConfig);

  const host = $('vela-chart');

  $('chart-status').textContent = 'Preparing chart surface...';

  await afterLayout();

  await whenSized(host);

  const bootSelection = symbolStore.selection();

  ws = new VelaWorkspace('#vela-chart', {

    layout: false,

    symbol: bootSelection.instrument.vela_symbol,

    timeframe: bootSelection.timeframe,

    bars: 300,

    live: true,

    theme: terminalTheme,

    persist: true,

  });

  chart = ws.chart;

  bindChartResize(host);

  $('chart-status').textContent = 'Connecting Vela providers...';

  await chart.data.registerProvider('broker', new BrokerMt5Provider());

  await chart.data.registerProvider('coinbase', new CoinbaseProvider());

  await chart.data.registerProvider('binance', new BinanceProvider());

  await applyVelaMarket(bootSelection);

  await chart.ready();

  await applyVelaMarket(symbolStore.selection());

  ws.setTheme(terminalTheme);

  chart.renderer.applyConfig({

    layout: {

      background: '#090e16',

      textColor: '#e7edf7',

    },

    grid: {

      vertLines: { color: 'rgba(124, 151, 187, 0.13)' },

      horzLines: { color: 'rgba(124, 151, 187, 0.13)' },

    },

  });

  ws.resize();

  chart.addNativeIndicator('vpvr');

  ws.resize();

  symbolStore.subscribe((selection) => { void applyVelaMarket(selection); });

}



async function brokerBarsAvailable(symbol: string, timeframe: string): Promise<boolean> {

  try {

    const payload = await json(`/bridge/bars?symbol=${encodeURIComponent(symbol)}&timeframe=${encodeURIComponent(timeframe)}&limit=2`) as { bars?: unknown[] };

    return Array.isArray(payload.bars) && payload.bars.length > 0;

  } catch {

    return false;

  }

}



async function applyVelaMarket(selection: ChartSelection): Promise<void> {

  if (!chart) return;

  const instrument = selection.instrument;

  paintSymbolChrome(selection);

  const brokerReady = await brokerBarsAvailable(instrument.broker_symbol, selection.timeframe);

  const market = brokerReady || !instrument.vela_fallback ? instrument.vela_symbol : instrument.vela_fallback;

  try {

    await chart.setMarket({ symbol: market, timeframe: selection.timeframe, bars: 300 });

    if (brokerReady) {

      $('chart-status').textContent = `Vela ${instrument.broker_symbol} · broker bars`;

    } else if (instrument.vela_fallback) {

      $('chart-status').textContent = `Vela fallback ${instrument.vela_fallback} · broker bars unavailable`;

    } else {

      $('chart-status').textContent = `Vela broker bars unavailable · ${instrument.broker_symbol}`;

    }

  } catch (error) {

    $('chart-status').textContent = `Vela market error: ${String(error)}`;

  }

  syncMarketDataSubscriptions(selection);

  void persistChartContext(selection);

}



function paintSymbolChrome(selection: ChartSelection): void {

  const instrument = selection.instrument;

  setText('chart-symbol-label', instrument.id);

  setText('chart-broker-symbol', instrument.broker_symbol);

  setText('chart-timeframe-label', selection.timeframe === 'D' ? 'D1' : `M${selection.timeframe}`);

  setText('chart-feed-label', instrument.execution ? 'BROKER + COINBASE BTC' : `BROKER ${instrument.broker_symbol}`);

  setText('brain-context-label', instrument.brain_execution ? 'LIVE BRAIN · BTCUSD' : 'CHART MONITOR · EXECUTION BTCUSD');

  const select = document.getElementById('symbol-selector') as HTMLSelectElement | null;

  if (select && select.value !== instrument.id) select.value = instrument.id;

  const tf = document.getElementById('timeframe-selector') as HTMLSelectElement | null;

  if (tf && tf.value !== selection.timeframe) tf.value = selection.timeframe;

}



function syncMarketDataSubscriptions(selection: ChartSelection): void {

  if (selection.instrument.id === 'BTCUSD') {

    connectCoinbaseMarketStream();

    return;

  }

  stopCoinbaseMarketStream();

  coinbaseSetStatus(false, `${selection.instrument.id} BROKER FEED`);

}



async function persistChartContext(selection: ChartSelection): Promise<void> {

  try {

    await fetch('/bridge/chart/context', {

      method: 'POST',

      headers: { 'Content-Type': 'application/json' },

      body: JSON.stringify({ instrument: selection.instrument.id, timeframe: selection.timeframe }),

    });

  } catch {

    /* chart selection still applies locally */

  }

}



async function loadChartCatalog(): Promise<void> {

  try {

    const payload = await json('/bridge/chart/symbols') as { instruments?: Array<Record<string, unknown>> };

    const rows = Array.isArray(payload.instruments) ? payload.instruments : [];

    if (!rows.length) return;

    symbolStore.replaceCatalog(rows.map((row) => ({

      id: String(row.id) as ChartSelection['instrument']['id'],

      label: String(row.label || row.id),

      broker_symbol: String(row.broker_symbol || row.id),

      coinbase: row.coinbase ? String(row.coinbase) : null,

      binance: row.binance ? String(row.binance) : null,

      vela_symbol: String(row.vela_symbol || `BROKER:${row.broker_symbol || row.id}`),

      vela_fallback: row.vela_fallback ? String(row.vela_fallback) : null,

      execution: row.execution === true,

      brain_execution: row.brain_execution === true,

    })));

  } catch {

    /* keep built-in catalog */

  }

}



function wireSymbolSelector(): void {

  const select = document.getElementById('symbol-selector') as HTMLSelectElement | null;

  const tf = document.getElementById('timeframe-selector') as HTMLSelectElement | null;

  if (select) {

    select.replaceChildren();

    for (const row of symbolStore.list()) {

      const option = document.createElement('option');

      option.value = row.id;

      option.textContent = row.label;

      select.append(option);

    }

    select.addEventListener('change', () => { symbolStore.select(select.value); });

  }

  if (tf) {

    tf.replaceChildren();

    for (const value of TIMEFRAMES) {

      const option = document.createElement('option');

      option.value = value;

      option.textContent = value === 'D' ? 'D1' : `M${value}`;

      tf.append(option);

    }

    tf.addEventListener('change', () => {

      const current = symbolStore.selection();

      symbolStore.select(current.instrument.id, tf.value);

    });

  }

}



let lastOrderBookSignature = "";

function renderOrderBook(book: {

  bids?: Array<[number, number] | number[]>;

  asks?: Array<[number, number] | number[]>;

  quality?: string;

  age_seconds?: number | null;

} | null): void {

  const asksHost = document.getElementById('book-asks');

  const bidsHost = document.getElementById('book-bids');

  const quality = document.getElementById('book-quality');

  if (!asksHost || !bidsHost) return;

  if (!book) {

    asksHost.innerHTML = '<div class="empty-note">Order book UNAVAILABLE</div>';

    bidsHost.replaceChildren();

    if (quality) quality.textContent = 'UNAVAILABLE';

    setText('book-imbalance', '\u2014');

    setText('book-mid', '\u2014');

    setText('book-state', 'UNAVAILABLE');

    return;

  }

  const bids = (book.bids || []).slice(0, 10);
  const asks = (book.asks || []).slice(0, 10);
  const q = book.quality || ((book.age_seconds ?? 99) <= 2 ? 'LIVE' : 'DELAYED');
  const signature = JSON.stringify([bids, asks, q]);
  if (signature === lastOrderBookSignature) { if (quality) quality.textContent = q; setText('book-state', q); return; }
  lastOrderBookSignature = signature;

  const paint = (host: HTMLElement, rows: Array<[number, number] | number[]>, invert: boolean) => {

    host.replaceChildren();

    const list = invert ? [...rows].reverse() : rows;

    for (const row of list) {

      const px = Number(row[0]);

      const qty = Number(row[1]);

      if (!Number.isFinite(px) || !Number.isFinite(qty)) continue;

      const el = document.createElement('div');

      el.className = 'book-row';

      el.innerHTML = `<span class="mono">${px.toFixed(1)}</span><span class="sz mono">${qty.toFixed(3)}</span>`;

      host.append(el);

    }

    if (!host.childElementCount) {

      host.innerHTML = '<div class="empty-note">No levels</div>';

    }

  };

  paint(asksHost, asks, true);

  paint(bidsHost, bids, false);

  const bestBid = bids.length ? Number(bids[0]![0]) : NaN;

  const bestAsk = asks.length ? Number(asks[0]![0]) : NaN;

  const bidVol = bids.reduce((sum, row) => sum + Number(row[1] || 0), 0);

  const askVol = asks.reduce((sum, row) => sum + Number(row[1] || 0), 0);

  const denom = bidVol + askVol;

  const imb = denom > 0 ? ((bidVol - askVol) / denom) * 100 : NaN;

  setText('book-imbalance', Number.isFinite(imb) ? `${imb >= 0 ? '+' : ''}${imb.toFixed(1)}%` : '\u2014');

  setText(

    'book-mid',

    Number.isFinite(bestBid) && Number.isFinite(bestAsk) ? ((bestBid + bestAsk) / 2).toFixed(1) : '\u2014',

  );

  if (quality) quality.textContent = q;
  setText('book-state', q);

}



function wireSectionNav(): void {

  const links = [...document.querySelectorAll<HTMLAnchorElement>('.nav-link[data-section]')];

  const sections = links

    .map(link => document.getElementById(link.dataset.section || ''))

    .filter((node): node is HTMLElement => !!node);



  const setActive = (id: string): void => {

    for (const link of links) {

      link.classList.toggle('is-active', link.dataset.section === id);

    }

  };



  for (const link of links) {

    link.addEventListener('click', () => {

      const id = link.dataset.section || 'trading';

      setActive(id);

    });

  }



  if (!('IntersectionObserver' in window) || sections.length === 0) return;

  const observer = new IntersectionObserver(

    entries => {

      const visible = entries

        .filter(entry => entry.isIntersecting)

        .sort((a, b) => b.intersectionRatio - a.intersectionRatio)[0];

      if (visible?.target?.id) setActive(visible.target.id);

    },

    { rootMargin: '-20% 0px -55% 0px', threshold: [0.15, 0.35, 0.6] },

  );

  for (const section of sections) observer.observe(section);

}



wireSectionNav();



void loadChartCatalog().finally(() => {

  wireSymbolSelector();

  void bootVela().catch(error => {

    console.error('Vela boot failed', error);

    $('chart-status').textContent = `Vela boot error: ${String(error)}`;

  });

});



function applyTape(events: ActivityEvent[]): void {

  let buy = 0;

  let sell = 0;

  let exit = 0;

  let queued = 0;

  let acked = 0;

  let sent = 0;

  let filled = 0;

  let rejected = 0;

  let other = 0;

  for (const item of events) {

    const side = String(item.side ?? '').toUpperCase();

    if (side === 'BUY' || side === 'GRID_BUY') buy += 1;

    else if (side === 'SELL' || side === 'GRID_SELL') sell += 1;

    else if (side === 'EXIT_LONG' || side === 'EXIT_SHORT') exit += 1;

    const phase = phaseOf(String(item.status || 'QUEUED'));

    switch (phase) {

      case 'queued':

        queued += 1;

        break;

      case 'received':

        acked += 1;

        break;

      case 'order_sent':

        sent += 1;

        break;

      case 'filled':

        filled += 1;

        break;

      case 'rejected':

        rejected += 1;

        break;

      case 'other':

        other += 1;

        break;

      default: {

        const exhaustive: never = phase;

        void exhaustive;

        break;

      }

    }

  }

  setText('sig-buy', String(buy));

  setText('sig-sell', String(sell));

  setText('sig-exit', String(exit));

  setText('exec-queued', String(queued));

  setText('exec-acked', String(acked));

  setText('exec-sent', String(sent));

  setText('exec-filled', String(filled));

  setText('exec-rejected', String(rejected));

  setText('exec-other', String(other));

  setText('basket-count', String(events.length));

  setText('basket-mix', `${buy} / ${sell} / ${exit}`);

  const latest = events[0];

  if (!latest) {

    setText('basket-last', '\u2014');

    setText('basket-status', '\u2014');

    setText('basket-age', '\u2014');

    return;

  }

  setText('basket-last', `${directiveLabel(String(latest.side ?? ''))} @ ${Number(latest.price) > 0 ? Number(latest.price).toFixed(2) : '\u2014'}`);

  setText('basket-status', String(latest.status || 'QUEUED').replaceAll('_', ' '));

  setText('basket-age', fmtAge(latest.received_at));

  const at = Number(latest.received_at) || 0;

  const id = String(latest.event_id ?? '');

  if (id === pinnedEventId || at >= localSignalAt) {

    paintSignal(String(latest.side ?? ''), Number(latest.price) || 0, at, id);

    const status = String(latest.status || 'QUEUED');

    setText('last-signal-state', pipelineLabel(status));

    const phase = phaseOf(status);

    const stage = phase === 'rejected' ? 'REJECTED' : status;

    const reason = status.toUpperCase().startsWith('REJECTED:') ? status.slice(status.indexOf(':') + 1) : '';

    reportPipeline(id, String(latest.side ?? ''), Number(latest.event_time) || at, Number(latest.price) || 0, stage, reason);

  }

  syncMirrors();

}



async function refreshActivity() {

  const host = $('activity-log');

  try {

    const response = await fetch(EXEC + '/activity', { cache: 'no-store' });

    if (!response.ok) throw new Error('Activity endpoint HTTP ' + response.status);

    const data = await response.json();

    const events: ActivityEvent[] = Array.isArray(data.events) ? data.events : [];

    const scroll = host.scrollTop;

    host.replaceChildren();

    for (const item of events.slice(0, 35)) {

      const row = document.createElement('div');

      row.className = 'activity-row';

      const side = String(item.side ?? '').toUpperCase();

      const status = String(item.status || 'QUEUED');

      const phase = phaseOf(status);

      row.dataset.phase = phase;

      row.dataset.side = side;

      const left = document.createElement('div');

      const title = document.createElement('b');

      title.textContent = side + ' \u00b7 ' + String(item.symbol);

      const meta = document.createElement('small');

      meta.textContent = `${String(item.event_id ?? '—')}  /  ${new Date(Number(item.received_at) * 1000).toLocaleTimeString()}  /  ${Number(item.price).toFixed(2)}`;

      left.append(title, meta);

      const state = document.createElement('span');

      state.className = phase === 'rejected' ? 'warn' : phase === 'filled' ? 'good' : '';

      state.textContent = pipelineLabel(status);

      row.append(left, state);

      host.append(row);

    }

    host.classList.toggle('is-empty', host.childElementCount === 0);

    if (!host.childElementCount) host.textContent = 'No Vela signals yet \u2014 waiting for setup.';

    host.scrollTop = scroll;

    tapeSeen = true;

    applyTape(events);

    const tape = document.getElementById('tape-state');

    if (tape) {

      tape.textContent = 'TAPE LIVE';

      tape.className = 'good';

    }

  } catch {

    host.classList.add('is-empty');

    host.textContent = 'Activity log unavailable \u2014 execution gateway offline.';

    const tape = document.getElementById('tape-state');

    if (tape) {

      tape.textContent = 'TAPE OFFLINE';

      tape.className = 'warn';

    }

    if (tapeSeen) setText('basket-age', 'STALE');

    ingestLink({ bridgeOk: document.body.dataset.link === 'live', gatewayOk: false, eaConnected: null });

  }

}



function paintQuoteExtras(quote: {

  bid?: number;

  ask?: number;

  spread?: number;

  last?: number;

  volume?: number;

  volume_real?: number;

  book_levels?: number;

  book_label?: string;

  received_at?: number;

}): void {

  const bid = Number(quote.bid);

  const ask = Number(quote.ask);

  setText('mid', Number.isFinite(bid) && Number.isFinite(ask) ? ((bid + ask) / 2).toFixed(2) : '\u2014');

  const last = Number(quote.last);

  setText('last-price', Number.isFinite(last) && last > 0 ? last.toFixed(2) : 'NO PRINT');

  const volume = Number(quote.volume_real || quote.volume || 0);

  setText('tick-volume', Number.isFinite(volume) ? String(volume) : '\u2014');

  setText('quote-age', fmtAge(quote.received_at));

  const levels = quote.book_levels == null ? '\u2014' : String(quote.book_levels);

  setText('book-state', `${labelize(quote.book_label)} \u00b7 ${levels}`);

  const spread = Number(quote.spread);

  const flag = document.getElementById('spread-flag');

  if (flag) {

    if (!Number.isFinite(spread)) {

      flag.textContent = '\u2014';

      flag.className = '';

    } else if (spread > SPREAD_GATE_USD) {

      flag.textContent = `OUTSIDE ${SPREAD_GATE_USD}`;

      flag.className = 'wide';

    } else {

      flag.textContent = `INSIDE ${SPREAD_GATE_USD}`;

      flag.className = 'ok';

    }

  }

  $('spread').classList.toggle('wide', Number.isFinite(spread) && spread > SPREAD_GATE_USD);

  if (Number.isFinite(spread)) ingestSpreadRisk(spread, SPREAD_GATE_USD);

  quoteSeen = true;

}



function paintHealthExtras(health: {

  uptime_seconds?: number;

  mode?: string;

  allow_orders?: boolean;

  events_accepted?: number;

  duplicates?: number;

  stale_events?: number;

  spread_rejects?: number;

  last_reject_reason?: string | null;

}, gateway: { mode?: string }): void {

  setText('uptime', formatUptime(health.uptime_seconds));

  setText('bridge-mode', health.mode ? labelize(health.mode) : '\u2014');

  setText('exec-mode', gateway.mode ? labelize(gateway.mode) : '\u2014');

  if (typeof health.allow_orders === 'boolean') {

    setText('orders-state', health.allow_orders ? 'ENABLED' : 'DISABLED');

    const orders = document.getElementById('orders-state');

    if (orders) orders.className = health.allow_orders ? 'warn' : 'good';

  } else {

    setText('orders-state', '\u2014');

  }

  const accepted = typeof health.events_accepted === 'number' ? `accepted ${health.events_accepted}` : null;

  const duplicates = typeof health.duplicates === 'number' ? `dup ${health.duplicates}` : null;

  const stale = typeof health.stale_events === 'number' ? `stale ${health.stale_events}` : null;

  const spreadRejects = typeof health.spread_rejects === 'number' ? `spread ${health.spread_rejects}` : null;

  const reason = health.last_reject_reason ? `last ${labelize(health.last_reject_reason)}` : null;

  const detail = [accepted, duplicates, stale, spreadRejects, reason].filter(Boolean).join(' \u00b7 ');

  setText('health-detail', detail || '\u2014');

}



function renderFlow(bars: FlowBar[]): void {

  const host = document.getElementById('flow-chart');

  const empty = document.getElementById('flow-empty');

  if (!host || !empty) return;

  const recent = bars.slice(-8);

  if (!recent.length) {

    host.hidden = true;

    host.replaceChildren();

    empty.hidden = false;

    empty.textContent = 'No Coinbase BTC-USD executed-trade bars yet.';

    setText('flow-delta', '\u2014');

    setText('flow-buy', '\u2014');

    setText('flow-sell', '\u2014');

    return;

  }

  let maxAbs = 0;

  const columns = recent.map(bar => {

    let buy = 0;

    let sell = 0;

    for (const level of bar.levels ?? []) {

      buy += Number(level.buyVolume) || 0;

      sell += Number(level.sellVolume) || 0;

    }

    const delta = buy - sell;

    maxAbs = Math.max(maxAbs, Math.abs(delta));

    return { bar, buy, sell, delta };

  });

  host.replaceChildren();

  for (const column of columns) {

    const wrap = document.createElement('div');

    const tone = column.delta > 0 ? 'up' : column.delta < 0 ? 'dn' : 'flat';

    wrap.className = `flow-col ${tone}`;

    const value = document.createElement('b');

    const shown = Math.round(column.delta * 10) / 10;

    value.textContent = shown > 0 ? `+${fmtQty(shown)}` : fmtQty(shown);

    const track = document.createElement('div');

    track.className = 'flow-track';

    const mark = document.createElement('i');

    if (tone !== 'flat') {

      const height = maxAbs > 0 ? Math.max(8, (Math.abs(column.delta) / maxAbs) * 100) : 0;

      mark.style.height = `${height}%`;

    }

    track.append(mark);

    const time = document.createElement('small');

    const open = Number(column.bar.openTime);

    time.textContent = Number.isFinite(open) ? new Date(open).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '\u2014';

    wrap.append(value, track, time);

    host.append(wrap);

  }

  const latest = columns[columns.length - 1];

  const deltaNode = document.getElementById('flow-delta');

  if (deltaNode && latest) {

    const shown = Math.round(latest.delta * 10) / 10;

    deltaNode.textContent = shown > 0 ? `+${fmtQty(shown)}` : fmtQty(shown);

    deltaNode.className = shown > 0 ? 'up' : shown < 0 ? 'dn' : '';

  }

  setText('flow-buy', latest ? fmtQty(latest.buy) : '\u2014');

  setText('flow-sell', latest ? fmtQty(latest.sell) : '\u2014');

  host.hidden = false;

  empty.hidden = true;

}



function renderProfile(bar: FlowBar | undefined): void {

  const host = document.getElementById('vp-chart');

  const empty = document.getElementById('vp-empty');

  if (!host || !empty) return;

  const levels = (bar?.levels ?? [])

    .map(level => ({

      price: Number(level.price),

      buy: Number(level.buyVolume) || 0,

      sell: Number(level.sellVolume) || 0,

    }))

    .filter(level => Number.isFinite(level.price))

    .sort((a, b) => b.price - a.price);

  if (!levels.length) {

    host.hidden = true;

    host.replaceChildren();

    empty.hidden = false;

    empty.textContent = 'No price levels in the latest footprint bar.';

    setText('vp-poc', 'POC \u2014');

    return;

  }

  let maxTotal = 0;

  let poc = levels[0]!;

  for (const level of levels) {

    const total = level.buy + level.sell;

    if (total > maxTotal) {

      maxTotal = total;

      poc = level;

    }

  }

  host.replaceChildren();

  for (const level of levels) {

    const row = document.createElement('div');

    row.className = level === poc ? 'vp-row poc' : 'vp-row';

    const price = document.createElement('span');

    price.className = 'vp-px';

    price.textContent = level.price.toFixed(2);

    const track = document.createElement('div');

    track.className = 'vp-track';

    const total = level.buy + level.sell;

    const width = maxTotal > 0 ? (total / maxTotal) * 100 : 0;

    const buy = document.createElement('i');

    buy.className = 'buy';

    const sell = document.createElement('i');

    sell.className = 'sell';

    buy.style.width = `${total > 0 ? (level.buy / total) * width : 0}%`;

    sell.style.width = `${total > 0 ? (level.sell / total) * width : 0}%`;

    track.append(buy, sell);

    const count = document.createElement('span');

    count.className = 'vp-n';

    count.textContent = fmtQty(total);

    row.append(price, track, count);

    host.append(row);

  }

  setText('vp-poc', `POC ${poc.price.toFixed(2)}`);

  host.hidden = false;

  empty.hidden = true;

}




type CoinbaseTrade = { price?: string | number; size?: string | number; side?: string; time?: string; trade_id?: number | string };
type CoinbaseLevel = [number, number];
let coinbaseSocket: WebSocket | null = null;
let coinbaseReconnectTimer = 0;
let coinbaseReconnectDelay = 1000;
let coinbaseLastMessageAt = 0;
let coinbaseTradeCount = 0;
let coinbaseRenderQueued = false;
let coinbaseBookRenderQueued = false;
let coinbaseLevelBids = new Map<number, number>();
let coinbaseLevelAsks = new Map<number, number>();
const coinbaseBars = new Map<number, FlowBar & { _levels: Map<number, { buy: number; sell: number }> }>();

function coinbaseSetStatus(connected: boolean, label = ''): void {
  const status = connected ? 'COINBASE LIVE' : (label || 'COINBASE CONNECTING');
  setStatus('exchange-status', status, connected);
  setText('book-quality', status);
  setText('book-state', status);
}

function coinbaseTopBook(): void {
  const bids: CoinbaseLevel[] = [...coinbaseLevelBids.entries()].filter(([, size]) => size > 0).sort((a,b) => b[0]-a[0]).slice(0,20);
  const asks: CoinbaseLevel[] = [...coinbaseLevelAsks.entries()].filter(([, size]) => size > 0).sort((a,b) => a[0]-b[0]).slice(0,20);
  renderOrderBook({ bids, asks, quality: 'COINBASE LIVE', age_seconds: Math.max(0, (Date.now()-coinbaseLastMessageAt)/1000) });
}

function scheduleCoinbaseBookRender(): void {
  if (coinbaseBookRenderQueued) return;
  coinbaseBookRenderQueued = true;
  requestAnimationFrame(() => { coinbaseBookRenderQueued = false; coinbaseTopBook(); });
}

function coinbaseAddTrades(trades: CoinbaseTrade[]): void {
  for (const trade of trades) {
    const price = Number(trade.price); const size = Number(trade.size); const time = Date.parse(String(trade.time || ''));
    if (!Number.isFinite(price) || price <= 0 || !Number.isFinite(size) || size <= 0) continue;
    const minute = Number.isFinite(time) ? Math.floor(time/60000)*60000 : Math.floor(Date.now()/60000)*60000;
    let bar = coinbaseBars.get(minute);
    if (!bar) { bar = { openTime: minute, levels: [], _levels: new Map() }; coinbaseBars.set(minute, bar); }
    const bucket = Math.round(price * 100) / 100;
    let level = bar._levels.get(bucket);
    if (!level) { level = { buy: 0, sell: 0 }; bar._levels.set(bucket, level); }
    const side = String(trade.side || '').toLowerCase();
    if (side === 'buy') level.buy += size; else if (side === 'sell') level.sell += size; else continue;
    coinbaseTradeCount += 1;
  }
  const keys = [...coinbaseBars.keys()].sort((a,b)=>a-b);
  while (keys.length > 8) coinbaseBars.delete(keys.shift()!);
  for (const bar of coinbaseBars.values()) bar.levels = [...bar._levels.entries()].map(([price,v]) => ({ price, buyVolume: v.buy, sellVolume: v.sell }));
  scheduleCoinbaseRender();
}

function scheduleCoinbaseRender(): void {
  if (coinbaseRenderQueued) return;
  coinbaseRenderQueued = true;
  requestAnimationFrame(() => {
    coinbaseRenderQueued = false;
    const bars = [...coinbaseBars.values()].sort((a,b)=>(a.openTime||0)-(b.openTime||0));
    if (!bars.length) return;
    renderFlow(bars); renderProfile(bars[bars.length-1]); flowHasData = true;
    setText('flow-meta', `${bars.length} bars | ${coinbaseTradeCount} Coinbase trades | LIVE`);
    noteFlow(`Coinbase BTC-USD executed trades | ${coinbaseTradeCount} trades | live`);
  });
}

function connectCoinbaseMarketStream(): void {
  if (document.hidden || (coinbaseSocket && (coinbaseSocket.readyState === WebSocket.OPEN || coinbaseSocket.readyState === WebSocket.CONNECTING))) return;
  coinbaseSetStatus(false, 'COINBASE CONNECTING');
  const socket = new WebSocket('wss://advanced-trade-ws.coinbase.com');
  coinbaseSocket = socket;
  socket.onopen = () => {
    coinbaseReconnectDelay = 1000; coinbaseLastMessageAt = Date.now();
    coinbaseLevelBids.clear(); coinbaseLevelAsks.clear(); coinbaseBars.clear(); coinbaseTradeCount = 0;
    socket.send(JSON.stringify({ type: 'subscribe', product_ids: ['BTC-USD'], channel: 'level2' }));
    socket.send(JSON.stringify({ type: 'subscribe', product_ids: ['BTC-USD'], channel: 'market_trades' }));
    socket.send(JSON.stringify({ type: 'subscribe', product_ids: ['BTC-USD'], channel: 'heartbeats' }));
  };
  socket.onmessage = event => {
    coinbaseLastMessageAt = Date.now();
    let msg: any; try { msg = JSON.parse(String(event.data)); } catch { return; }
    if (msg.type === 'error') { console.error('Coinbase WS error', msg); coinbaseSetStatus(false, 'COINBASE FEED ERROR'); return; }
    if (msg.channel === 'subscriptions') { coinbaseSetStatus(true); return; }
    if (msg.channel === 'l2_data' && Array.isArray(msg.events)) {
      for (const entry of msg.events) {
        if (entry.product_id !== 'BTC-USD' || !Array.isArray(entry.updates)) continue;
        if (entry.type === 'snapshot') { coinbaseLevelBids.clear(); coinbaseLevelAsks.clear(); }
        for (const update of entry.updates) {
          const px = Number(update.price_level); const sz = Number(update.new_quantity);
          if (!Number.isFinite(px) || !Number.isFinite(sz)) continue;
          const side = String(update.side).toLowerCase();
          const book = side === 'bid' ? coinbaseLevelBids : side === 'offer' ? coinbaseLevelAsks : null;
          if (!book) continue;
          if (sz <= 0) book.delete(px); else book.set(px, sz);
        }
      }
      scheduleCoinbaseBookRender(); return;
    }
    if (msg.channel === 'market_trades' && Array.isArray(msg.events)) {
      for (const entry of msg.events) if (Array.isArray(entry.trades)) coinbaseAddTrades(entry.trades as CoinbaseTrade[]);
    }
  };
  socket.onerror = () => coinbaseSetStatus(false, 'COINBASE SOCKET ERROR');
  socket.onclose = () => {
    if (coinbaseSocket === socket) coinbaseSocket = null;
    coinbaseSetStatus(false, 'COINBASE RECONNECTING');
    if (!document.hidden) { window.clearTimeout(coinbaseReconnectTimer); coinbaseReconnectTimer = window.setTimeout(connectCoinbaseMarketStream, coinbaseReconnectDelay); coinbaseReconnectDelay = Math.min(30000, coinbaseReconnectDelay*2); }
  };
}

function stopCoinbaseMarketStream(): void {
  window.clearTimeout(coinbaseReconnectTimer);
  if (coinbaseSocket) { const socket=coinbaseSocket; coinbaseSocket=null; socket.onclose=null; socket.close(); }
}


async function loadSpec(): Promise<void> {

  try {

    const spec = await json(`${BRIDGE}/symbol`);

    if (!spec.ok) throw new Error(spec.error || 'symbol unavailable');

    const parts = [

      spec.digits == null ? null : `DIGITS ${spec.digits}`,

      spec.point == null ? null : `POINT ${spec.point}`,

      spec.tick_size == null ? null : `TICK ${spec.tick_size}`,

      spec.volume_min == null ? null : `MIN LOT ${spec.volume_min}`,

      spec.volume_step == null ? null : `STEP ${spec.volume_step}`,

      spec.contract_size == null ? null : `CONTRACT ${spec.contract_size}`,

    ].filter(Boolean);

    setText('spec-line', parts.join('   ') || 'Instrument spec unavailable');

  } catch {

    setText('spec-line', 'Instrument spec unavailable');

  }

}



type BasketStatus = {

  flat?: boolean;

  side?: string;

  grid_level?: number;

  position_count?: number;

  total_lots?: number | string;

  avg_entry?: number;

  floating_pl?: number;

  basket_tp?: number;

  tp_distance?: number;

  hard_stop?: number;

  hard_distance?: number;

  currency?: string;

  received_at?: number;

  positions?: Array<{
    ticket?: number | string;
    position_id?: number | string;
    side?: string;
    lots?: number | string;
    avg_entry?: number;
    profit?: number;
  }>;

};

function renderDirectionalRail(side: 'BUY' | 'SELL', positions: NonNullable<BasketStatus['positions']>, currency: string): void {
  const key = side.toLowerCase();
  const rows = positions.filter(p => String(p.side || '').toUpperCase() === side);
  const lots = rows.reduce((sum, p) => sum + (Number(p.lots) || 0), 0);
  const pnl = rows.reduce((sum, p) => sum + (Number(p.profit) || 0), 0);
  const weighted = rows.reduce((sum, p) => sum + (Number(p.avg_entry) || 0) * (Number(p.lots) || 0), 0);
  const avg = lots > 0 ? weighted / lots : 0;
  const card = document.getElementById('position-rail-' + key);
  if (card) {
    card.dataset.pl = pnl > 0 ? 'up' : pnl < 0 ? 'down' : 'flat';
    card.classList.toggle('pl-positive', pnl > 0);
    card.classList.toggle('pl-negative', pnl < 0);
  }
  setText(key + '-live', rows.length ? 'LIVE' : 'FLAT');
  setText(key + '-lots', rows.length ? lots.toFixed(2) : '—');
  setText(key + '-positions', String(rows.length));
  setText(key + '-avg', rows.length && avg > 0 ? avg.toFixed(2) : '—');
  setText(key + '-pl', pnl.toFixed(2) + ' ' + (currency || 'USD'));
  setText(key + '-status', rows.length ? 'OPEN · ' + rows.length + (rows.length === 1 ? ' LEG' : ' LEGS') : 'FLAT');
}

async function refreshAccountSummary(): Promise<void> {

  const brainBase = selectedBrokerBase || BRIDGE;

  try {

    const data = await json(`${brainBase}/account-summary`) as Record<string, unknown>;

    if (data.ok === true && data.balance != null && data.equity != null) {

      const currency = data.currency ? ` ${String(data.currency)}` : '';

      setText('acct-balance', `${Number(data.balance).toFixed(2)}${currency}`);

      setText('acct-equity', `${Number(data.equity).toFixed(2)}${currency}`);

      return;

    }

  } catch {

    /* keep waiting label */

  }

  setText('acct-balance', 'WAITING FOR MT5');

  setText('acct-equity', 'WAITING FOR MT5');

}



async function refreshBasketStatus(): Promise<void> {

  const live = document.getElementById('basket-live');

  try {

    const response = await fetch(`${EXEC}/basket-status`, {


      cache: 'no-store',

    });

    if (!response.ok) throw new Error(`Basket status HTTP ${response.status}`);

    const data = await response.json();

    const basket = (data.basket ?? null) as BasketStatus | null;
    const directionalPositions = Array.isArray(basket?.positions) ? basket.positions : [];
    renderDirectionalRail('BUY', directionalPositions, basket?.currency || 'USD');
    renderDirectionalRail('SELL', directionalPositions, basket?.currency || 'USD');

    if (!basket || basket.flat) {

      if (live) {

        live.textContent = 'FLAT';

        live.className = '';

      }

      paintAssessment('WAITING');

      setText('basket-grid', '0');

      setText('basket-side', 'FLAT');

      setText('basket-positions', '0');

      setText('basket-lots', '\u2014');

      setText('basket-avg', '\u2014');

      setText('basket-pl', '\u2014');

      setText('basket-target', '\u2014');

      setText('basket-target-distance', '\u2014');

      setText('basket-unit-status', 'FLAT');

      ingestBasket(basket && basket.flat ? basket : null);

      syncMirrors();

      return;

    }

    if (live) {

      live.textContent = 'LIVE';

      live.className = 'good';

    }

    const cur = basket.currency ? ` ${basket.currency}` : '';

    const direction = String(basket.side ?? '').toUpperCase();

    setText('basket-grid', String(basket.grid_level ?? '\u2014'));

    setText('basket-side', direction ? directiveLabel(direction) : '\u2014');

    setText('basket-positions', String(basket.position_count ?? '\u2014'));

    setText('basket-lots', basket.total_lots == null ? '\u2014' : String(basket.total_lots));

    setText('basket-avg', basket.avg_entry == null || !Number.isFinite(Number(basket.avg_entry)) || Number(basket.avg_entry) <= 0 ? '\u2014' : Number(basket.avg_entry).toFixed(2));

    setText('basket-pl', basket.floating_pl == null ? '\u2014' : `${Number(basket.floating_pl).toFixed(2)}${cur}`);

    setText('basket-target', basket.basket_tp == null ? '\u2014' : Number(basket.basket_tp).toFixed(2));

    setText('basket-target-distance', basket.tp_distance == null ? '\u2014' : Number(basket.tp_distance).toFixed(2));

    const legs = Number(basket.position_count);

    const unitLabel = Number.isFinite(legs) && legs > 1 ? `OPEN · ${legs} LEGS` : 'OPEN';

    setText('basket-unit-status', unitLabel);

    ingestBasket(basket);

    syncMirrors();

  } catch {

    if (live) {

      live.textContent = 'OFFLINE';

      live.className = 'warn';

    }

    setText('basket-unit-status', 'UNAVAILABLE');

    syncMirrors();

  }

}



async function refresh() {

  $('clock').textContent = new Date().toLocaleTimeString();

  setStatus('frontend-status', 'LIVE', true);



  const brokerDiscovery = await fetchBrokerDiscovery();

  // Select status feeds only after discovery proves one connected DEMO terminal.
  // Keep the last confirmed broker during a transient discovery miss so REST
  // polling cannot paint every Core Systems chip OFFLINE while SSE/WS are live.
  const discoveredBase = brokerBridgeBase(brokerDiscovery);
  const brokerBase = discoveredBase
    || ((brokerDiscovery == null || brokerDiscovery.ok !== true) ? (selectedBrokerBase || null) : null);
  await ensureSelectedBrokerTransports(brokerDiscovery);

  // Never mix the selected broker's MT5 telemetry with another broker's gateway heartbeat.
  const execHealthPath = brokerBase === '/tickmill-bridge'
    ? '/tickmill-exec-health'
    : brokerBase === BRIDGE ? EXEC : null;

  const [execResult, quoteResult, healthResult] = execHealthPath && brokerBase
    ? await Promise.all([
        fetchExecHealth(execHealthPath),
        fetchQuoteAt(brokerBase),
        fetchHealthAt(brokerBase),
      ])
    : [null, null, null];



  paintBrokerIdentity(brokerDiscovery);

  paintDetectedBrokers(brokerDiscovery);

  const bridgeOk = healthResult != null;
  const gatewayOk = execResult != null && execResult.ok === true;

  if (!bridgeOk && (streamConnected || wsConnected)) {
    setStatus('frontend-status', 'LIVE', true);
    syncMirrors();
    return;
  }

  const eaConnected = gatewayOk ? Boolean(execResult.ea_connected) : null;

  const mt5Connected = Boolean(

    quoteResult?.ok

      || (healthResult?.mt5_connected === true

        && typeof healthResult.last_mt5_quote_at === 'number'

        && (Date.now() / 1000 - Number(healthResult.last_mt5_quote_at)) <= 5),

  );



  // Bridge HTTP is independent of MT5 IPC.

  setStatus('bridge-status', bridgeOk ? 'CONNECTED' : 'DISCONNECTED', bridgeOk ? true : false);



  // Gateway only CONNECTED when /exec/health returns ok.

  setStatus('gateway-status', gatewayOk ? 'CONNECTED' : 'DISCONNECTED', gatewayOk ? true : false);



  // EA only CONNECTED on a fresh heartbeat from the gateway.

  if (eaConnected === true) setStatus('ea-status', 'CONNECTED', true);

  else if (eaConnected === false) setStatus('ea-status', 'NO HEARTBEAT', false);

  else setStatus('ea-status', 'UNKNOWN', false);



  // MT5 only CONNECTED when a live quote (or fresh health quote age) confirms IPC.

  if (mt5Connected && quoteResult?.quote) {

    const quote = quoteResult.quote as { bid: number; ask: number; spread: number };

    const bid = Number(quote.bid);

    const ask = Number(quote.ask);

    writePrice('bid', bid.toFixed(2));

    writePrice('ask', ask.toFixed(2));

    const mid = Number.isFinite(bid) && Number.isFinite(ask) ? ((bid + ask) / 2).toFixed(2) : '\u2014';

    writeLivePrice(mid);

    const spreadNode = document.getElementById('spread');

    if (spreadNode) {

      spreadNode.textContent = Number.isFinite(Number(quote.spread))

        ? `spr ${Number(quote.spread).toFixed(1)}`

        : '';

    }

    setStatus('mt5-status', 'CONNECTED', true);

    $('mt5-status').parentElement?.classList.add('is-live');

    setStatus('broker-status', 'LIVE', true);

    try {

      paintQuoteExtras(quote);

    } catch (extra) {

      console.warn('Quote extras failed', extra);

    }

  } else if (mt5Connected) {

    setStatus('mt5-status', 'CONNECTED', true);

    $('mt5-status').parentElement?.classList.add('is-live');

    setStatus('broker-status', 'LIVE', true);

  } else {

    setStatus('mt5-status', bridgeOk ? 'IPC DOWN' : 'DISCONNECTED', false);

    $('mt5-status').parentElement?.classList.remove('is-live');

    setStatus('broker-status', 'OFFLINE', false);

    setText('quote-age', quoteSeen ? 'STALE' : '\u2014');

    const flag = document.getElementById('spread-flag');

    if (flag) {

      flag.textContent = quoteSeen ? 'STALE' : '\u2014';

      flag.className = quoteSeen ? 'wide' : '';

    }

  }



  if (bridgeOk && healthResult) {

    $('events').textContent = String(healthResult.events_received ?? 0);

    $('rejected').textContent = String(healthResult.events_rejected ?? 0);

  }



  if (gatewayOk && execResult) {

    setText('queue-live', String(execResult.queue ?? 0));

  } else {

    setText('queue-live', '\u2014');

  }



  const signalNode = document.getElementById('signal-status');

  if (signalNode && (signalNode.textContent === '0' || signalNode.textContent === '')) {

    signalNode.textContent = pipelineStatusLine;

  }



  const exchangeOk = (document.getElementById('exchange-status')?.textContent || '').includes('COINBASE LIVE');
  const allCritical = bridgeOk && exchangeOk && gatewayOk && mt5Connected && eaConnected === true;

  document.body.dataset.link = allCritical ? 'live' : (bridgeOk || gatewayOk ? 'degraded' : 'down');

  setText(

    'system-state',

    allCritical ? 'SYSTEM ONLINE' : bridgeOk || gatewayOk ? 'SYSTEM DEGRADED' : 'SYSTEM OFFLINE',

  );

  const orb = document.getElementById('health-orb');

  if (allCritical) {

    orb?.classList.add('live');

    orb?.classList.remove('down');

  } else {

    orb?.classList.remove('live');

    orb?.classList.add('down');

  }



  try {

    if (bridgeOk && healthResult) {

      paintHealthExtras(

        healthResult as Parameters<typeof paintHealthExtras>[0],

        (execResult ?? {}) as Parameters<typeof paintHealthExtras>[1],

      );

    }

  } catch (extra) {

    console.warn('Dashboard extras failed', extra);

  }



  noteLink(

    bridgeOk,

    gatewayOk,

    eaConnected,

    gatewayOk && execResult ? Number(execResult.queue ?? 0) : null,

  );



  void refreshActivity();

  void refreshBasketStatus();

  void refreshAccountSummary();


  syncMirrors();

}



function thesisFromBasketUi(): number {

  // Fallback only when /brain is on-demand; live controller already uses EA basket side.

  const live = document.getElementById('basket-live')?.textContent || '';

  if (live !== 'LIVE') return 0;

  const side = (document.getElementById('basket-side')?.textContent || '').toUpperCase();

  if (side.includes('BUY') || side.includes('LONG')) return 1;

  if (side.includes('SELL') || side.includes('SHORT')) return -1;

  return 0;

}





let lastBotIntentKey = '';

const botIntentHistory: Array<{ at: string; title: string; detail: string; tone: string }> = [];

function humanizeIntentReason(raw: string): string {
  const value = String(raw || '').trim();
  if (!value) return 'Waiting for a clear market thesis.';
  const key = value.toLowerCase().replace(/[_-]+/g, ' ').replace(/\s+/g, ' ').trim();
  if (key.includes('original thesis unavailable') && key.includes('normal retracement')) {
    return 'Original thesis is not yet confirmed. Reassessing the current retracement.';
  }
  return key.charAt(0).toUpperCase() + key.slice(1).replace(/[.!?]*$/, '.');
}

function paintBotIntent(state: string, action: string, reason: string, confidence: number, ctrl: {

  allow_entries?: boolean; allow_exits?: boolean; execution_policy?: string; execute_enabled?: boolean;

  opportunity?: string; data_quality?: string; last_block_reason?: string;

}): void {

  const normalized = state.toUpperCase();

  const actionUpper = action.toUpperCase();

  const entriesAllowed = ctrl.allow_entries === true;

  const exitsAllowed = ctrl.allow_exits !== false;

  let title = 'SCANNING MARKET';

  let detail = humanizeIntentReason(reason);

  let tone = 'neutral';

  if (normalized === 'BUY' || normalized === 'STRONG_BUY' || actionUpper.includes('BUY')) {

    title = entriesAllowed ? 'BUY DECISION — CHECKING EXECUTION' : 'BUY SIGNAL BLOCKED — EXIT ONLY';

    detail = entriesAllowed ? 'Brain BUY decision. ' + detail : 'No order will be opened. New entries are disabled by policy. ' + detail;

    tone = entriesAllowed ? 'buy' : 'blocked';

  } else if (normalized === 'SELL' || normalized === 'STRONG_SELL' || actionUpper.includes('SELL')) {

    title = entriesAllowed ? 'SELL DECISION — CHECKING EXECUTION' : 'SELL SIGNAL BLOCKED — EXIT ONLY';

    detail = entriesAllowed ? 'Brain SELL decision. ' + detail : 'No order will be opened. New entries are disabled by policy. ' + detail;

    tone = entriesAllowed ? 'sell' : 'blocked';

  } else if (normalized === 'EXIT' || actionUpper.includes('EXIT')) {

    title = exitsAllowed ? 'EXIT DECISION — AWAITING MT5 CONFIRMATION' : 'EXIT DECISION — EXECUTION DISABLED';

    detail = (exitsAllowed ? 'Brain requested an exit; this is not a confirmed close yet. ' : 'Exit execution is disabled. ') + detail;

    tone = exitsAllowed ? 'exit' : 'blocked';

  } else if (normalized === 'HOLD') {

    title = 'HOLD — NO ORDER SENT';

    detail = 'Brain keeps current posture. ' + detail;

  } else if (normalized === 'REVERSE' || normalized.includes('REVERS')) {

    title = 'REVERSAL DETECTED — EXIT PATH ONLY';

    detail = 'No reverse entry is permitted while exit-only policy is active. ' + detail;

    tone = 'exit';

  } else {

    title = 'SCANNING — NO ACTIONABLE COMMAND';

  }

  const feed = document.getElementById('chart-action-feed');

  if (feed) {

    feed.dataset.tone = tone;

    const heading = feed.querySelector('[data-intent-title]');

    const body = feed.querySelector('[data-intent-detail]');

    const conf = feed.querySelector('[data-intent-confidence]');

    if (heading) heading.textContent = title;

    if (body) body.textContent = detail;

    if (conf) conf.textContent = Math.round(confidence * 100) + '%';



    const opportunity = String(ctrl.opportunity || '').toUpperCase();

    const quality = String(ctrl.data_quality || '').toUpperCase();

    const block = String(ctrl.last_block_reason || '').trim();

    const blockedReason = block || reason;

    const isAction = ['BUY','SELL','STRONG_BUY','STRONG_SELL'].includes(normalized) ||

      actionUpper === 'BUY' || actionUpper === 'SELL';

    const isExit = normalized === 'EXIT' || actionUpper.includes('EXIT');

    const isHold = normalized === 'HOLD';

    const hasConflict = /CONFLICT|INSUFFICIENT|NO_ACTIONABLE|MISSING|STALE|UNAVAILABLE|SPREAD|BLOCK|INVALID/i.test(blockedReason);

    const readyState = /READY|IMMINENT|ACTIONABLE/i.test(normalized) || /READY|IMMINENT/i.test(opportunity);

    const stage = isExit ? 'execute' : isAction && entriesAllowed ? 'execute' :

      (isHold || hasConflict || readyState || (opportunity && opportunity !== 'NONE')) ? 'validate' : 'scan';

    feed.dataset.stage = stage;

    const setStep = (name: string, textValue: string, status: string) => {

      const node = feed.querySelector<HTMLElement>('[data-radar-step="' + name + '"]');

      if (!node) return;

      node.classList.remove('is-done','is-active','is-blocked','is-locked','is-armed');

      if (status !== 'idle') node.classList.add('is-' + status);

      const small = node.querySelector('small');

      if (small) small.textContent = textValue;

    };

    setStep('scan', quality && quality !== 'MIXED' ? 'FEED ' + quality : 'LIVE MARKET FEED', 'done');

    if (isHold || hasConflict || readyState || (opportunity && opportunity !== 'NONE')) {

      const validationText = hasConflict ? 'BLOCKED · ' + blockedReason.replaceAll('_',' ').slice(0,42) :

        readyState ? 'SETUP READY · BRAIN CONFIRMED' :

        opportunity ? 'SETUP ' + opportunity.replaceAll('_',' ') : 'WAITING · EVIDENCE NOT ALIGNED';

      // A HOLD is a completed Brain assessment, not a permanently-running validation.
      // Keep it green once the assessment is complete; reserve blue pulse for pending evidence.
      const validationStatus = hasConflict ? 'blocked' :
        (readyState || (opportunity && opportunity !== 'NONE') || isHold) ? 'done' : 'active';
      setStep('validate', validationText, validationStatus);

    } else setStep('validate','AWAITING ACTIONABLE EVIDENCE','idle');



    const summary = feed.querySelector('[data-radar-summary]');

    const sub = feed.querySelector('[data-radar-sub]');

    if (isExit) {

      setStep('execute','EXIT REQUEST · AWAITING MT5','active');

      if (summary) summary.textContent='EXIT IN PROGRESS';

      if (sub) sub.textContent='WAITING FOR BROKER DEAL CONFIRMATION';

    } else if (isAction && !entriesAllowed) {

      setStep('execute','BLOCKED · ' + String(ctrl.execution_policy || 'EXIT ONLY').replaceAll('_',' '),'blocked');

      if (summary) summary.textContent='ENTRY BLOCKED BY POLICY';

      if (sub) sub.textContent='NO NEW POSITION WILL BE OPENED';

    } else if (isAction && entriesAllowed) {

      setStep('execute','ACTIONABLE · ROUTING TO GATEWAY','active');

      if (summary) summary.textContent='NEXT TRADE · EXECUTION CHECK';

      if (sub) sub.textContent='BRAIN SIGNAL IS NOT A FILL';

    } else {

      setStep('execute',entriesAllowed ? 'ARMED · WAITING FOR BRAIN' : 'ENTRY LOCKED · EXIT ONLY',entriesAllowed ? 'armed' : 'locked');

      if (summary) summary.textContent=hasConflict ? 'BLOCKED · WAITING FOR CLEAN EVIDENCE' :

        isHold ? 'WAITING · THESIS STILL UNDER REVIEW' : 'SCANNING FOR NEXT SETUP';

      if (sub) sub.textContent=entriesAllowed ? 'NO ACTIONABLE COMMAND' : 'ENTRY POLICY DISABLED · EXIT PATH AVAILABLE';

    }

    const mode = feed.querySelector('#trade-mode');

    if (mode) mode.textContent=entriesAllowed ? 'ENTRY + EXIT' : 'EXIT ONLY';

  }

  // Timeline dedupe: intention class only — ignore confidence jitter / reason wording churn.

  const key = [normalized, actionUpper, title, ctrl.execution_policy || ''].join('|');

  if (key === lastBotIntentKey) return;

  lastBotIntentKey = key;

  botIntentHistory.unshift({ at: new Date().toLocaleTimeString(), title, detail, tone });

  botIntentHistory.splice(100);

  const log = document.getElementById('bot-intent-log');

  if (!log) return;

  log.replaceChildren();

  for (const item of botIntentHistory) {

    const row = document.createElement('div');

    row.className = 'timeline-row';

    row.dataset.tone = item.tone;

    const time = document.createElement('time');

    time.textContent = item.at;

    const left = document.createElement('div');

    const heading = document.createElement('b');

    heading.textContent = item.title;

    const desc = document.createElement('small');

    desc.textContent = item.detail;

    left.append(heading, desc);

    row.append(time, left);

    log.append(row);

  }

}



function paintBrainFromLive(

  d: Record<string, unknown>,

  ctrl: Record<string, unknown>,

): void {

  setText('brain-state', String(d.state || 'WAIT'));

  setText('brain-action', String(d.action || d.state || '\u2014'));

  setText('brain-confidence', d.confidence == null ? '\u2014' : `${(Number(d.confidence) * 100).toFixed(0)}%`);

  setText('brain-regime', labelize(d.regime));

  setText('brain-opportunity', labelize(d.opportunity));

  setText('brain-quality', labelize(d.data_quality || 'mixed'));

  setText('brain-mode', String(d.mode_hint || '\u2014'));

  setText('brain-thesis', labelize(d.thesis_status || 'none'));

  const thesis = (d.thesis || {}) as Record<string, unknown>;

  setText('brain-thesis-class', labelize(thesis.classification || '\u2014'));

  setText('brain-market-state', labelize(String(thesis.opportunity_state || '\u2014')));

  setText('brain-market-regime', labelize(String(thesis.market_regime || d.regime || '\u2014')));

  setText('brain-entry-quality', labelize(String(thesis.entry_quality || '\u2014')));

  setText('brain-management', labelize(String(thesis.management_mode || d.mode_hint || '\u2014')));

  setText('brain-decision-label', String(thesis.decision_label || d.entry_reason || '\u2014').slice(0, 140));

  setText('brain-previous', String(thesis.previous_decision || '\u2014').slice(0, 80));

  const holdReasons = Array.isArray(thesis.hold_reasons) ? thesis.hold_reasons as string[] : [];

  const exitReasons = Array.isArray(thesis.exit_reasons) ? thesis.exit_reasons as string[] : [];

  setText(

    'brain-hold-exit',

    [...holdReasons.slice(0, 2), ...exitReasons.slice(0, 2)].join(' · ') || '\u2014',

  );

  setText('brain-opposite', labelize(String(thesis.opposite_opportunity || '\u2014')));

  const weakenAt = Number(thesis.first_weakening_at);

  setText(

    'brain-weakening',

    Number.isFinite(weakenAt) && weakenAt > 0 ? new Date(weakenAt * 1000).toLocaleTimeString() : '\u2014',

  );

  const pressure = (thesis.exit_pressure || {}) as Record<string, unknown>;

  setText(

    'brain-exit-pressure',

    pressure.independent_families == null

      ? '\u2014'

      : `families ${String(pressure.independent_families)} · structure ${pressure.structure_hard ? 'hard' : 'soft'} · flow ${pressure.flow_hard ? 'hard' : 'soft'}`,

  );

  const autopsy = (ctrl.last_autopsy || null) as Record<string, unknown> | null;

  setText('brain-autopsy', autopsy ? String(autopsy.explanation || '\u2014').slice(0, 140) : '\u2014');

  const learning = (ctrl.learning_report || {}) as Record<string, unknown>;

  const byRegime = (learning.by_regime || {}) as Record<string, Record<string, unknown>>;

  const regimeBits = Object.entries(byRegime).slice(0, 3).map(([name, row]) => {

    const wr = row.win_rate == null ? '\u2014' : `${Math.round(Number(row.win_rate) * 100)}%`;

    return `${name} ${wr} n=${String(row.trades ?? 0)}`;

  });

  setText('brain-learn-regime', regimeBits.length ? regimeBits.join(' · ') : (learning.completed_trades ? String(learning.win_rate ?? '\u2014') : 'no completed autopsies'));

  const avgMfe = learning.avg_mfe;

  const avgMae = learning.avg_mae;

  setText(

    'brain-learn-excursions',

    avgMfe == null && avgMae == null ? '\u2014' : `${avgMfe ?? '\u2014'} / ${avgMae ?? '\u2014'}`,

  );

  setText('brain-learn-giveback', learning.avg_giveback == null ? '\u2014' : String(learning.avg_giveback));

  setText(

    'brain-learning',

    learning.mode

      ? `${String(learning.mode)} · live params unchanged · ${Array.isArray(learning.recommendations) ? learning.recommendations.length : 0} pending`

      : '\u2014',

  );

  const reason = String(thesis.decision_label || d.exit_reason || d.entry_reason || '\u2014');

  setText('brain-reason', reason.slice(0, 140));

  const support = Array.isArray(d.supporting_modules) ? d.supporting_modules : [];

  const oppose = Array.isArray(d.opposing_modules) ? d.opposing_modules : [];

  setText('brain-support', support.length ? support.slice(0, 5).join(' · ') : '\u2014');

  setText('brain-oppose', oppose.length ? oppose.slice(0, 5).join(' · ') : '\u2014');

  setText(

    'brain-bullish',

    Array.isArray(d.bullish_evidence) && d.bullish_evidence.length

      ? (d.bullish_evidence as string[]).slice(0, 3).join(' · ')

      : '\u2014',

  );

  setText(

    'brain-bearish',

    Array.isArray(d.bearish_evidence) && d.bearish_evidence.length

      ? (d.bearish_evidence as string[]).slice(0, 3).join(' · ')

      : '\u2014',

  );

  const entriesAllowed = ctrl.allow_entries === true;

  const exitsAllowed = ctrl.allow_exits !== false;

  const ctrlLabel = !ctrl.running
    ? 'OFFLINE'
    : !ctrl.healthy
      ? 'STALE'
      : ctrl.execute_enabled
        ? (!entriesAllowed && exitsAllowed ? 'EXIT ONLY' : !entriesAllowed ? 'LOCKED' : 'LIVE EXEC')
        : 'MONITOR ONLY';

  // Update both the detailed header and the Core Systems mirror from the same broker snapshot.
  setStatus('brain-controller', ctrlLabel, ctrl.running === true && ctrl.healthy === true);

  setText('brain-block', String(ctrl.last_block_reason || '\u2014'));

  const submit = (ctrl.last_submit || null) as Record<string, unknown> | null;

  if (submit && submit.payload) {

    const payload = submit.payload as Record<string, unknown>;

    setText(

      'brain-last-submit',

      `${submit.ok ? 'OK' : 'FAIL'} ${String(payload.side || '')} ${String(payload.event_id || '')}`.trim(),

    );

  } else {

    setText('brain-last-submit', '\u2014');

  }

  const policyLabel = !ctrl.execute_enabled
    ? 'MONITOR ONLY'
    : !entriesAllowed
      ? (exitsAllowed ? 'EXIT ONLY' : 'LOCKED')
      : (exitsAllowed ? 'ENTRIES + EXITS' : 'ENTRIES ONLY');

  setText('exec-policy', policyLabel);

  setText('policy-entries', entriesAllowed ? 'ON' : 'OFF');

  setText('policy-exits', exitsAllowed ? 'ON' : 'OFF');

  const entriesNode = document.getElementById('policy-entries');

  const exitsNode = document.getElementById('policy-exits');

  if (entriesNode) entriesNode.className = entriesAllowed ? 'warn' : 'good';

  if (exitsNode) exitsNode.className = exitsAllowed ? 'good' : 'warn';

  const peak = Number(ctrl.peak_profit);

  setText('pos-peak', Number.isFinite(peak) && peak > 0 ? peak.toFixed(2) : '\u2014');

  const floor = Number(ctrl.profit_lock_floor);

  setText('pos-lock-floor', Number.isFinite(floor) && floor > 0 ? floor.toFixed(2) : 'OFF');

  const risk = document.getElementById('brain-risk');

  if (risk) {

    risk.textContent = ctrl.operational_risk

      ? String(ctrl.operational_risk)

      : 'Python Brain only. UI is read-only and cannot place orders.';

  }

  const dir = Number(d.direction || 0);

  setText('brain-bias', dir > 0 ? 'BULLISH' : dir < 0 ? 'BEARISH' : 'NEUTRAL');

  paintBotIntent(

    String(d.state || 'WAIT'),

    String(d.action || d.state || 'WAIT'),

    reason,

    Number(d.confidence ?? 0),

    {

      allow_entries: entriesAllowed,

      allow_exits: exitsAllowed,

      execution_policy: String(ctrl.execution_policy || ''),

      execute_enabled: ctrl.execute_enabled === true,

      opportunity: String(d.opportunity || ''),

      data_quality: String(d.data_quality || ''),

      last_block_reason: String(ctrl.last_block_reason || ''),

    },

  );

}



function paintBasketFromLive(basket: Record<string, unknown> | null | undefined): void {

  const live = document.getElementById('basket-live');
  const directionalPositions = Array.isArray(basket?.positions)
    ? basket.positions as NonNullable<BasketStatus['positions']>
    : [];
  const currency = String(basket?.currency || 'USD');
  renderDirectionalRail('BUY', directionalPositions, currency);
  renderDirectionalRail('SELL', directionalPositions, currency);

  if (!basket || basket.flat) {

    if (live) {

      live.textContent = 'FLAT';

      live.className = '';

    }

    paintAssessment('WAITING');

    setText('basket-grid', '0');

    setText('basket-side', 'FLAT');

    setText('basket-positions', '0');

    setText('basket-lots', '\u2014');

    setText('basket-avg', '\u2014');

    setText('basket-pl', '\u2014');

    setText('basket-target', '\u2014');

    setText('basket-target-distance', '\u2014');

    setText('basket-unit-status', 'FLAT');

    ingestBasket(basket && basket.flat ? (basket as BasketStatus) : null);

    syncMirrors();

    return;

  }

  if (live) {

    live.textContent = 'LIVE';

    live.className = 'good';

  }

  const cur = basket.currency ? ` ${basket.currency}` : '';

  const direction = String(basket.side ?? '').toUpperCase();

  setText('basket-grid', String(basket.grid_level ?? '\u2014'));

  setText('basket-side', direction ? directiveLabel(direction) : '\u2014');

  setText('basket-positions', String(basket.position_count ?? '\u2014'));

  setText('basket-lots', basket.total_lots == null ? '\u2014' : String(basket.total_lots));

  setText('basket-avg', basket.avg_entry == null || !Number.isFinite(Number(basket.avg_entry)) || Number(basket.avg_entry) <= 0 ? '\u2014' : Number(basket.avg_entry).toFixed(2));

  setText('basket-pl', basket.floating_pl == null ? '\u2014' : `${Number(basket.floating_pl).toFixed(2)}${cur}`);

  setText('basket-target', basket.basket_tp == null ? '\u2014' : Number(basket.basket_tp).toFixed(2));

  setText('basket-target-distance', basket.tp_distance == null ? '\u2014' : Number(basket.tp_distance).toFixed(2));

  const legs = Number(basket.position_count);

  const unitLabel = Number.isFinite(legs) && legs > 1 ? `OPEN · ${legs} LEGS` : 'OPEN';

  setText('basket-unit-status', unitLabel);

  ingestBasket(basket as BasketStatus);

  syncMirrors();

}



function paintLiveActivity(rows: Array<Record<string, unknown>>): void {

  const host = document.getElementById('live-activity-feed');

  if (!host) return;

  host.replaceChildren();

  for (const item of rows.slice(0, 40)) {

    const row = document.createElement('div');

    row.className = 'activity-row';

    const kind = String(item.kind || item.source || 'event').toUpperCase();

    const left = document.createElement('div');

    const title = document.createElement('b');

    title.textContent = [

      kind,

      item.action || item.side || '',

      item.status || '',

    ].filter(Boolean).join(' · ');

    const meta = document.createElement('small');

    const at = Number(item.at);

    const when = Number.isFinite(at) && at > 0 ? new Date(at * 1000).toLocaleTimeString() : '\u2014';

    meta.textContent = [

      when,

      String(item.source || ''),

      String(item.reason || item.detail || item.event_id || ''),

    ].filter(Boolean).join('  /  ').slice(0, 180);

    left.append(title, meta);

    const state = document.createElement('span');

    state.textContent = item.thesis_status

      ? labelize(item.thesis_status)

      : item.ok === false

        ? 'FAIL'

        : item.ok === true

          ? 'OK'

          : '';

    row.append(left, state);

    host.append(row);

  }

  host.classList.toggle('is-empty', host.childElementCount === 0);

  if (!host.childElementCount) host.textContent = 'No live activity yet.';

  setText('activity-stream-state', rows.length ? 'LIVE' : 'IDLE');

}



function paintStreamState(state: StreamState, detail?: string): void {

  setText('stream-state', state);

  const chip = document.querySelector('.chip.stream') as HTMLElement | null;

  if (chip) chip.dataset.stream = state;

  const live = document.getElementById('header-live');

  if (live) {

    live.classList.toggle('is-off', state !== 'CONNECTED');

    live.innerHTML = `<i></i> ${state === 'CONNECTED' ? 'LIVE' : state}`;

  }

  if (detail) {

    const node = document.getElementById('stream-fresh');

    if (node && state !== 'CONNECTED') node.textContent = detail;

  }

}



function paintFreshness(fresh: Record<string, unknown> | undefined, serverTime?: number): void {

  const quoteAge = Number(fresh?.quote_age_seconds);

  const brainAge = Number(fresh?.brain_age_seconds);

  const parts = [

    Number.isFinite(quoteAge) ? `Q ${quoteAge.toFixed(1)}s` : null,

    Number.isFinite(brainAge) ? `B ${brainAge.toFixed(1)}s` : null,

    serverTime ? new Date(serverTime * 1000).toLocaleTimeString() : null,

  ].filter(Boolean);

  setText('stream-fresh', parts.join(' · ') || 'WAITING');

  const staleQuote = Number.isFinite(quoteAge) && quoteAge > 5;

  const staleBrain = Number.isFinite(brainAge) && brainAge > 5;

  document.body.dataset.fresh = staleQuote || staleBrain ? 'stale' : 'live';

}



type OrderFlowSignalView = {
  setup?: string;
  side?: string;
  active?: boolean;
  confidence?: number;
  status?: string;
  reason?: string;
};

function paintOrderflowSignals(raw: unknown, feedOk: boolean, strategyEnabled: boolean): void {
  const rows = Array.isArray(raw) ? raw as OrderFlowSignalView[] : [];
  const slugs: Record<string, string> = {
    ABSORPTION: 'absorption',
    EXHAUSTION: 'exhaustion',
    IMBALANCE: 'imbalance',
    DELTA_DIVERGENCE: 'delta-divergence',
    TRAPPED_TRADERS: 'trapped-traders',
  };
  let active = 0;
  for (const signal of rows) {
    const slug = slugs[String(signal.setup || '')];
    const side = String(signal.side || '').toLowerCase();
    if (!slug || (side !== 'buy' && side !== 'sell')) continue;
    const host = document.getElementById(`of-${slug}-${side}`);
    if (!host) continue;
    const isActive = signal.active === true;
    if (isActive) active += 1;
    host.dataset.active = isActive ? 'true' : 'false';
    const status = document.getElementById(`of-${slug}-${side}-status`);
    const confidence = document.getElementById(`of-${slug}-${side}-confidence`);
    const reason = document.getElementById(`of-${slug}-${side}-reason`);
    if (status) status.textContent = isActive ? 'SIGNAL ACTIVE' : feedOk ? 'SCANNING' : 'FEED WAIT';
    if (confidence) confidence.textContent = isActive && Number.isFinite(Number(signal.confidence))
      ? `${Math.round(Number(signal.confidence) * 100)}% CONF`
      : '—';
    if (reason) reason.textContent = isActive
      ? String(signal.reason || 'Setup conditions met').replaceAll('_', ' ').slice(0, 76)
      : feedOk ? 'Waiting for setup' : 'Waiting for verified exchange data';
  }
  const status = document.getElementById('of-monitor-status');
  const count = document.getElementById('of-monitor-count');
  if (status) status.textContent = !feedOk ? 'FEED WAIT' : strategyEnabled ? 'LIVE · EXECUTION ON' : 'LIVE · MONITOR ONLY';
  if (count) count.textContent = `${active} ACTIVE`;
}

function applyLiveSnapshot(snap: LiveSnapshot): void {

  $('clock').textContent = new Date().toLocaleTimeString();

  setStatus('frontend-status', 'LIVE', true);

  paintFreshness(snap.freshness as Record<string, unknown> | undefined, snap.server_time);



  const quote = snap.quote as {

    bid?: number; ask?: number; spread?: number; last?: number; volume?: number;

    volume_real?: number; book_levels?: number; book_label?: string; received_at?: number;

  } | null;

  const mt5Connected = snap.mt5?.connected === true && !!quote;

  if (mt5Connected && quote) {

    const bid = Number(quote.bid);

    const ask = Number(quote.ask);

    writePrice('bid', Number.isFinite(bid) ? bid.toFixed(2) : '\u2014');

    writePrice('ask', Number.isFinite(ask) ? ask.toFixed(2) : '\u2014');

    writeLivePrice(Number.isFinite(bid) && Number.isFinite(ask) ? ((bid + ask) / 2).toFixed(2) : '\u2014');

    setText('spread', Number.isFinite(Number(quote.spread)) ? Number(quote.spread).toFixed(2) : '\u2014');

    paintQuoteExtras(quote);

    setStatus('mt5-status', 'CONNECTED', true);

    $('mt5-status').parentElement?.classList.add('is-live');

    setStatus('broker-status', 'LIVE', true);

  } else {

    setStatus('mt5-status', snap.quote_error ? 'IPC DOWN' : 'DISCONNECTED', false);

    $('mt5-status').parentElement?.classList.remove('is-live');

    setStatus('broker-status', 'OFFLINE', false);

    setText('quote-age', quoteSeen ? 'STALE' : '\u2014');

  }



  const feedStatus = (snap.market_feed?.status || {}) as Record<string, unknown>;
  const controller = (snap.controller || {}) as Record<string, unknown>;
  paintOrderflowSignals(controller.orderflow_signals, feedStatus.tape_healthy === true || feedStatus.healthy === true, controller.orderflow_strategy_enabled === true);
  setStatus('bridge-status', 'CONNECTED', true);



  const gw = snap.gateway?.health || {};

  const gatewayOk = snap.gateway?.ok === true && gw.ok !== false;

  const eaConnected = gw.ea_connected === true;

  setStatus('gateway-status', gatewayOk ? 'CONNECTED' : 'DISCONNECTED', gatewayOk);

  setStatus('ea-status', eaConnected ? 'CONNECTED' : gatewayOk ? 'WAITING' : 'OFFLINE', eaConnected);



  if (snap.health) {

    $('events').textContent = String(snap.health.events_received ?? 0);

    $('rejected').textContent = String(snap.health.events_rejected ?? 0);

    try {

      paintHealthExtras(

        snap.health as Parameters<typeof paintHealthExtras>[0],

        (gw || {}) as Parameters<typeof paintHealthExtras>[1],

      );

    } catch {

      /* ignore paint extras */

    }

  }

  setText('queue-live', gatewayOk ? String(gw.queue ?? 0) : '\u2014');
  paintBasketFromLive(snap.basket as Record<string, unknown> | null);

  if (snap.decision && snap.controller) {

    paintBrainFromLive(snap.decision as Record<string, unknown>, snap.controller as Record<string, unknown>);

  } else if (snap.controller) {

    const ctrl = snap.controller as Record<string, unknown>;
    const entriesAllowed = ctrl.allow_entries === true;
    const exitsAllowed = ctrl.allow_exits !== false;
    const ctrlLabel = !ctrl.running
      ? 'OFFLINE'
      : !ctrl.healthy
        ? 'STALE'
        : ctrl.execute_enabled
          ? (!entriesAllowed && exitsAllowed ? 'EXIT ONLY' : !entriesAllowed ? 'LOCKED' : 'LIVE EXEC')
          : 'MONITOR ONLY';

    setStatus('brain-controller', ctrlLabel, ctrl.running === true && ctrl.healthy === true);
    setText('exec-policy', !entriesAllowed && exitsAllowed ? 'EXIT ONLY' : !entriesAllowed ? 'LOCKED' : exitsAllowed ? 'ENTRIES + EXITS' : 'ENTRIES ONLY');
    setText('brain-block', String(ctrl.last_block_reason || '\u2014'));

  }



  if (Array.isArray(snap.execution_events)) {

    applyTape(snap.execution_events as ActivityEvent[]);

    const host = $('activity-log');

    const scroll = host.scrollTop;

    host.replaceChildren();

    for (const item of snap.execution_events.slice(0, 35) as ActivityEvent[]) {

      const row = document.createElement('div');

      row.className = 'activity-row';

      const side = String(item.side ?? '').toUpperCase();

      const status = String(item.status || 'QUEUED');

      const phase = phaseOf(status);

      row.dataset.phase = phase;

      row.dataset.side = side;

      const left = document.createElement('div');

      const title = document.createElement('b');

      title.textContent = side + ' \u00b7 ' + String(item.symbol ?? 'BTCUSD');

      const meta = document.createElement('small');

      meta.textContent = `${String(item.event_id ?? '—')}  /  ${new Date(Number(item.received_at) * 1000).toLocaleTimeString()}  /  ${Number(item.price || 0).toFixed(2)}`;

      left.append(title, meta);

      const state = document.createElement('span');

      state.className = phase === 'rejected' ? 'warn' : phase === 'filled' ? 'good' : '';

      state.textContent = pipelineLabel(status);

      row.append(left, state);

      host.append(row);

    }

    host.classList.toggle('is-empty', host.childElementCount === 0);

    if (!host.childElementCount) host.textContent = 'No execution events yet.';

    host.scrollTop = scroll;

    tapeSeen = true;

    setText('tape-state', 'TAPE LIVE');

  }



  if (Array.isArray(snap.activity)) {

    paintLiveActivity(snap.activity as Array<Record<string, unknown>>);

  }



  const exchangeOk = (document.getElementById('exchange-status')?.textContent || '').includes('COINBASE LIVE');
  const allCritical = gatewayOk && mt5Connected && eaConnected && exchangeOk;

  document.body.dataset.link = allCritical ? 'live' : gatewayOk || mt5Connected ? 'degraded' : 'down';

  setText(

    'system-state',

    allCritical ? 'SYSTEM ONLINE' : gatewayOk || mt5Connected ? 'SYSTEM DEGRADED' : 'SYSTEM OFFLINE',

  );

  const orb = document.getElementById('health-orb');

  if (allCritical) {

    orb?.classList.add('live');

    orb?.classList.remove('down');

  } else {

    orb?.classList.remove('live');

    orb?.classList.add('down');

  }

  noteLink(true, gatewayOk, eaConnected, gatewayOk ? Number(gw.queue ?? 0) : null);

  syncMirrors();

}



async function refreshBrain(): Promise<void> {

  // Fallback only when SSE is down — still read-only.

  try {

    const brainBase = selectedBrokerBase;
    if (!brainBase) return;

    const q = new URLSearchParams({ thesis: String(thesisFromBasketUi()) });

    const data = await json(`${brainBase}/brain?${q}`);

    if (!data.ok) return;

    const ctrl = (data.controller || {}) as Record<string, unknown>;

    if (data.decision) {
      paintBrainFromLive(
        data.decision as Record<string, unknown>,
        ctrl,
      );
      return;
    }

    if (ctrl.running === true) {
      const entriesAllowed = ctrl.allow_entries === true;
      const exitsAllowed = ctrl.allow_exits !== false;
      const ctrlLabel = ctrl.starting === true
        ? 'STARTING'
        : !ctrl.healthy
        ? 'STALE'
        : ctrl.execute_enabled
          ? (!entriesAllowed && exitsAllowed ? 'EXIT ONLY' : !entriesAllowed ? 'LOCKED' : 'LIVE EXEC')
          : 'MONITOR ONLY';
      setStatus('brain-controller', ctrlLabel, ctrl.healthy === true);
      setText('brain-state', 'WAIT');
      return;
    }

  } catch {

    if (streamConnected || wsConnected) return;

    setText('brain-state', 'OFFLINE');

    setText('brain-controller', 'OFFLINE');

  }

}



function applyQuoteTick(snap: LiveSnapshot): void {

  const quote = snap.quote as {

    bid?: number; ask?: number; spread?: number; last?: number; volume?: number;

    volume_real?: number; book_levels?: number; book_label?: string; received_at?: number;

  } | null;

  if (!quote) return;

  paintBidAsk(Number(quote.bid), Number(quote.ask), Number(quote.spread));

  paintQuoteExtras(quote);

  paintFreshness(snap.freshness as Record<string, unknown> | undefined, snap.server_time);

  if (snap.mt5?.connected === true) {

    setStatus('mt5-status', 'CONNECTED', true);

    $('mt5-status').parentElement?.classList.add('is-live');

  }

}



function paintBidAsk(bid: number, ask: number, spread: number): void {

  if (Number.isFinite(bid)) writePrice('bid', bid.toFixed(2));

  if (Number.isFinite(ask)) writePrice('ask', ask.toFixed(2));

  if (Number.isFinite(bid) && Number.isFinite(ask)) {

    writeLivePrice(((bid + ask) / 2).toFixed(2));

  }

  if (Number.isFinite(spread)) setText('spread', spread.toFixed(2));

}



let streamConnected = false;

let wsConnected = false;

let selectedBrokerBase: string | null | undefined = undefined;

let ultraWs: UltraLiveSocket | null = null;

let liveStream: LiveBridgeStream | null = null;



async function ensureSelectedBrokerTransports(
  discovery: Record<string, unknown> | null,
): Promise<void> {

  // Keep an established connection during a temporary discovery outage.
  if (!discovery || discovery.ok !== true) return;

  const selectedBase = brokerBridgeBase(discovery);
  if (selectedBase === selectedBrokerBase) return;

  // Tear down the old broker's transports before attaching to the newly detected one.
  liveStream?.stop();
  liveStream = null;
  ultraWs?.stop();
  ultraWs = null;
  streamConnected = false;
  wsConnected = false;
  selectedBrokerBase = selectedBase;

  if (!selectedBase) {
    paintStreamState('DISCONNECTED', 'no_unique_demo_terminal');
    setStatus('mt5-status', 'NO UNIQUE BROKER', false);
    $('mt5-status').parentElement?.classList.remove('is-live');
    document.body.dataset.transport = 'none';
    return;
  }

  const wsPath = selectedBase === '/tickmill-bridge'
    ? '/tickmill-ws-live'
    : '/ws-live';
  const wsUrl = `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}${wsPath}`;

  ultraWs = new UltraLiveSocket(wsUrl, {
    onQuote: (msg) => {
      wsConnected = true;
      streamConnected = true;
      paintBidAsk(Number(msg.b), Number(msg.a), Number(msg.s));
      setStatus('mt5-status', 'CONNECTED', true);
      $('mt5-status').parentElement?.classList.add('is-live');
      paintFreshness({ quote_age_seconds: msg.fresh_s }, msg.ts?.py_rx_wall);
      paintStreamState('CONNECTED', 'ws_quote');
    },
    onState: (state, detail) => {
      wsConnected = state === 'CONNECTED';
      if (wsConnected) streamConnected = true;
      paintStreamState(state, detail);
      document.body.dataset.stream = state;
      document.body.dataset.transport = wsConnected ? 'ws' : 'sse';
    },
    onError: (message) => setText('stream-fresh', message.slice(0, 48)),
  });

  liveStream = new LiveBridgeStream(`${selectedBase}/stream`, {
    onSnapshot: (snap) => {
      // SSE carries full brain/basket state; WS carries ultra-fast quotes.
      streamConnected = true;
      applyLiveSnapshot(snap);
    },
    onQuote: (snap) => {
      // Only use SSE quotes when WebSocket is down.
      if (wsConnected) return;
      streamConnected = true;
      applyQuoteTick(snap);
    },
    onHeartbeat: (snap) => {
      streamConnected = true;
      paintFreshness(snap.freshness as Record<string, unknown> | undefined, snap.server_time);
      if (!wsConnected) paintStreamState('CONNECTED', 'sse_heartbeat');
    },
    onState: (state, detail) => {
      if (!wsConnected) {
        streamConnected = state === 'CONNECTED';
        paintStreamState(state, detail);
        document.body.dataset.stream = state;
      }
    },
    onError: (message) => {
      if (!wsConnected) setText('stream-fresh', message.slice(0, 48));
    },
  });

  ultraWs.start();
  liveStream.start();
}



void loadSpec();

void refresh();

// Keep broker discovery and the selected terminal's REST health refreshed even while SSE is connected.
window.setInterval(() => { void refresh(); }, 15000);

// Directional BUY/SELL rails are painted from the existing push-based live snapshot.
 // No separate timer polling: basket changes arrive through LiveBridgeStream SSE.

// Fallback poll only while both push transports are down.

window.setInterval(() => {

  if (streamConnected || wsConnected) return;

  void refresh();

  void refreshBrain();

}, 2000);

// Footprint data is a separate REST feed, not part of either push transport.
// Keep it polling even when the quote/event WebSocket is connected.
connectCoinbaseMarketStream();

window.setInterval(() => {
  if (!document.hidden && coinbaseSocket?.readyState === WebSocket.OPEN && coinbaseLastMessageAt > 0 && Date.now() - coinbaseLastMessageAt > 15000) {
    coinbaseSetStatus(false, 'COINBASE STALE ? RECONNECTING');
    coinbaseSocket.close();
  }
}, 3000);

document.addEventListener('visibilitychange', () => { if (document.hidden) stopCoinbaseMarketStream(); else if (symbolStore.selection().instrument.id === 'BTCUSD') connectCoinbaseMarketStream(); });

window.addEventListener('beforeunload', () => {
  stopCoinbaseMarketStream();

  ultraWs?.stop();
  liveStream?.stop();

  // Close the active broker-specific transports when leaving the dashboard.

  try {

    ws?.destroy();

  } catch {

    /* ignore */

  }

});

