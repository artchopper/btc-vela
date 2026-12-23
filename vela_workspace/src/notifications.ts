/** iPhone-style Dynamic Island notifications — UI only, driven by real backend events. */

export type NoticeCertainty = 'confirmed' | 'analysis' | 'prediction';
export type NoticeTone = 'buy' | 'sell' | 'warn' | 'analysis' | 'neutral';

export type NoticeKind =
  | 'MARKET_SCAN'
  | 'OPPORTUNITY'
  | 'WAITING_CONFIRMATION'
  | 'BUY_PREP'
  | 'SELL_PREP'
  | 'TRADE_OPENED'
  | 'STACK_APPROVED'
  | 'GRID_RECOVERY'
  | 'REVERSAL_WARNING'
  | 'BASKET_UPDATE'
  | 'BASKET_CLOSE'
  | 'CONNECTION_WARNING'
  | 'RISK_WARNING'
  | 'SIGNAL_PROPOSED'
  | 'ORDER_PATH';

export type Notice = {
  id: string;
  kind: NoticeKind;
  title: string;
  what: string;
  why: string;
  plan: string;
  expect: string;
  certainty: NoticeCertainty;
  tone: NoticeTone;
  sticky: boolean;
  at: number;
  sourceKey: string;
};

type BrainSnapshot = {
  state: string;
  confidence: number | null;
  regime: string;
  opportunity: string;
  mode: string;
  reason: string;
  direction: number;
  timestamp?: number;
};

type ActivityItem = {
  event_id?: string;
  side?: string;
  symbol?: string;
  price?: number;
  event_time?: number;
  received_at?: number;
  status?: string;
  updated_at?: number;
};

type BasketSnap = {
  flat?: boolean;
  side?: string;
  position_count?: number;
  total_lots?: number | string;
  floating_pl?: number;
  basket_tp?: number;
  tp_distance?: number;
  hard_stop?: number;
  hard_distance?: number;
  currency?: string;
  received_at?: number;
};

type LinkSnap = {
  bridgeOk: boolean;
  gatewayOk: boolean;
  eaConnected: boolean | null;
};

const HISTORY_MAX = 48;
const COMPACT_MS = 5200;
const HIDE_MS = 7800;
const reduceMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;

let history: Notice[] = [];
let seenKeys = new Set<string>();
let islandHideTimer = 0;
let islandCompactTimer = 0;
let expanded = false;
let soundEnabled = false;
let lastBrainKey = '';
let lastBasketKey = '';
let lastLinkKey = '';
let prevBasketLive: 'unknown' | 'flat' | 'live' | 'offline' = 'unknown';
let activityFingerprints = new Set<string>();
let bootstrappedActivity = false;

function $(id: string): HTMLElement | null {
  return document.getElementById(id);
}

function certaintyLabel(c: NoticeCertainty): string {
  switch (c) {
    case 'confirmed':
      return 'Confirmed data';
    case 'analysis':
      return 'Analysis';
    case 'prediction':
      return 'Prediction / expectation';
    default: {
      const _x: never = c;
      return _x;
    }
  }
}

function kindTitle(kind: NoticeKind): string {
  switch (kind) {
    case 'MARKET_SCAN':
      return 'Market scan';
    case 'OPPORTUNITY':
      return 'Opportunity detected';
    case 'WAITING_CONFIRMATION':
      return 'Waiting for confirmation';
    case 'BUY_PREP':
      return 'Buy preparation';
    case 'SELL_PREP':
      return 'Sell preparation';
    case 'TRADE_OPENED':
      return 'Trade opened';
    case 'STACK_APPROVED':
      return 'Stack approved';
    case 'GRID_RECOVERY':
      return 'Grid / recovery';
    case 'REVERSAL_WARNING':
      return 'Reversal warning';
    case 'BASKET_UPDATE':
      return 'Basket update';
    case 'BASKET_CLOSE':
      return 'Basket close';
    case 'CONNECTION_WARNING':
      return 'Connection warning';
    case 'RISK_WARNING':
      return 'Risk warning';
    case 'SIGNAL_PROPOSED':
      return 'Signal proposed';
    case 'ORDER_PATH':
      return 'Order path update';
    default: {
      const _x: never = kind;
      return _x;
    }
  }
}

function pushHistory(notice: Notice): void {
  history = [notice, ...history.filter(item => item.sourceKey !== notice.sourceKey)].slice(0, HISTORY_MAX);
  renderHistory();
  updateBellBadge();
}

function updateBellBadge(): void {
  const badge = $('notify-badge');
  if (!badge) return;
  const stickyOpen = history.some(item => item.sticky);
  const count = Math.min(history.length, 9);
  badge.hidden = history.length === 0;
  badge.textContent = stickyOpen ? '!' : String(count);
  badge.classList.toggle('is-alert', stickyOpen);
}

function renderHistory(): void {
  const list = $('notify-history-list');
  if (!list) return;
  list.replaceChildren();
  if (!history.length) {
    const empty = document.createElement('p');
    empty.className = 'notify-empty';
    empty.textContent = 'No live notifications yet — waiting for real bridge / MT5 events.';
    list.append(empty);
    return;
  }
  for (const item of history) {
    const row = document.createElement('button');
    row.type = 'button';
    row.className = `notify-history-row tone-${item.tone}`;
    row.innerHTML = '';
    const top = document.createElement('div');
    top.className = 'notify-history-top';
    const title = document.createElement('b');
    title.textContent = item.title;
    const meta = document.createElement('span');
    meta.textContent = `${certaintyLabel(item.certainty)} · ${new Date(item.at).toLocaleTimeString()}`;
    top.append(title, meta);
    const body = document.createElement('p');
    body.textContent = item.what;
    row.append(top, body);
    row.addEventListener('click', () => showIsland(item, true));
    list.append(row);
  }
}

function setIslandExpanded(next: boolean): void {
  expanded = next;
  const island = $('dynamic-island');
  island?.classList.toggle('is-expanded', next);
}

function scheduleIslandLifecycle(notice: Notice): void {
  window.clearTimeout(islandCompactTimer);
  window.clearTimeout(islandHideTimer);
  if (notice.sticky) return;
  const compactDelay = reduceMotion() ? 1200 : COMPACT_MS;
  const hideDelay = reduceMotion() ? 2200 : HIDE_MS;
  islandCompactTimer = window.setTimeout(() => setIslandExpanded(false), compactDelay);
  islandHideTimer = window.setTimeout(() => hideIsland(), hideDelay);
}

function hideIsland(): void {
  const island = $('dynamic-island');
  if (!island) return;
  if (island.dataset.sticky === '1') return;
  island.classList.remove('is-visible', 'is-expanded', 'is-compact');
  island.setAttribute('aria-hidden', 'true');
}

function paintIsland(notice: Notice): void {
  const island = $('dynamic-island');
  if (!island) return;
  island.dataset.tone = notice.tone;
  island.dataset.sticky = notice.sticky ? '1' : '0';
  island.dataset.kind = notice.kind;
  const title = $('island-title');
  const what = $('island-what');
  const why = $('island-why');
  const plan = $('island-plan');
  const expect = $('island-expect');
  const certainty = $('island-certainty');
  const compact = $('island-compact');
  if (title) title.textContent = notice.title;
  if (what) what.textContent = notice.what;
  if (why) why.textContent = notice.why;
  if (plan) plan.textContent = notice.plan;
  if (expect) expect.textContent = notice.expect;
  if (certainty) certainty.textContent = certaintyLabel(notice.certainty);
  if (compact) compact.textContent = `${notice.title}: ${notice.what}`;
}

function showIsland(_notice: Notice, _forceExpand = false): void {
  // Institutional UI removed Dynamic Island / bell popups.
  // Events remain available via brain strip + decision timeline only.
  return;
}

function maybePulse(notice: Notice): void {
  if (reduceMotion()) return;
  try {
    if (notice.sticky || notice.tone === 'warn') {
      navigator.vibrate?.([18, 40, 18]);
    } else if (notice.certainty === 'confirmed') {
      navigator.vibrate?.(12);
    }
  } catch {
    /* vibration unsupported */
  }
  if (!soundEnabled) return;
  try {
    const Ctx = window.AudioContext || (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
    if (!Ctx) return;
    const ctx = new Ctx();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = 'sine';
    osc.frequency.value = notice.tone === 'warn' ? 420 : notice.tone === 'buy' ? 660 : notice.tone === 'sell' ? 520 : 580;
    gain.gain.value = 0.0001;
    osc.connect(gain);
    gain.connect(ctx.destination);
    const now = ctx.currentTime;
    gain.gain.exponentialRampToValueAtTime(0.03, now + 0.02);
    gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.18);
    osc.start(now);
    osc.stop(now + 0.2);
    window.setTimeout(() => void ctx.close(), 260);
  } catch {
    /* audio blocked */
  }
}

function emit(partial: Omit<Notice, 'id' | 'at' | 'title'> & { title?: string }): Notice | null {
  if (seenKeys.has(partial.sourceKey)) {
    const existing = history.find(item => item.sourceKey === partial.sourceKey);
    if (existing?.sticky && partial.sticky) {
      showIsland(existing, true);
      return existing;
    }
    return null;
  }
  seenKeys.add(partial.sourceKey);
  if (seenKeys.size > 400) {
    seenKeys = new Set([...seenKeys].slice(-200));
  }
  const notice: Notice = {
    id: `n-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
    at: Date.now(),
    title: partial.title ?? kindTitle(partial.kind),
    kind: partial.kind,
    what: partial.what,
    why: partial.why,
    plan: partial.plan,
    expect: partial.expect,
    certainty: partial.certainty,
    tone: partial.tone,
    sticky: partial.sticky,
    sourceKey: partial.sourceKey,
  };
  pushHistory(notice);
  showIsland(notice, true);
  return notice;
}

function confText(confidence: number | null): string {
  if (confidence == null || !Number.isFinite(confidence)) return 'confidence not provided';
  return `${(confidence * 100).toFixed(0)}% confidence (brain output)`;
}

function phaseOf(status: string): 'queued' | 'received' | 'order_sent' | 'filled' | 'rejected' | 'other' {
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

export function ingestBrain(decision: BrainSnapshot): void {
  const state = String(decision.state || 'WAIT').toUpperCase();
  const mode = String(decision.mode || 'WAIT').toUpperCase();
  const opportunity = String(decision.opportunity || 'NONE').toUpperCase();
  const regime = String(decision.regime || '').trim();
  const reason = String(decision.reason || '').trim() || 'No entry_reason field from brain.';
  const key = `${state}|${mode}|${opportunity}|${regime}|${reason}|${decision.direction}|${decision.confidence ?? ''}`;
  if (key === lastBrainKey) return;
  lastBrainKey = key;

  if (regime) {
    emit({
      kind: 'MARKET_SCAN',
      sourceKey: `scan:${regime}:${state}`,
      tone: 'analysis',
      certainty: 'analysis',
      sticky: false,
      what: `Market regime read as ${regime.replaceAll('_', ' ')}. Brain state ${state}.`,
      why: reason,
      plan: `Mode hint ${mode}. Direction bias ${decision.direction > 0 ? 'bullish' : decision.direction < 0 ? 'bearish' : 'neutral'}.`,
      expect: 'This is analysis only — no MT5 fill is implied.',
    });
  }

  if (opportunity && opportunity !== 'NONE') {
    emit({
      kind: 'OPPORTUNITY',
      sourceKey: `opp:${opportunity}:${state}:${mode}`,
      tone: 'analysis',
      certainty: 'analysis',
      sticky: false,
      what: `Opportunity type ${opportunity.replaceAll('_', ' ')} with state ${state}.`,
      why: `${reason} · ${confText(decision.confidence)}`,
      plan: decision.direction > 0
        ? 'Brain leans long if a Pine BUY path confirms.'
        : decision.direction < 0
          ? 'Brain leans short if a Pine SELL path confirms.'
          : 'Brain sees a setup but direction is neutral.',
      expect: 'Wait for a live signal / MT5 confirmation before treating this as a trade.',
    });
  }

  if (state === 'WAIT' && (decision.direction !== 0 || mode === 'WAIT')) {
    emit({
      kind: 'WAITING_CONFIRMATION',
      sourceKey: `wait:${mode}:${decision.direction}:${opportunity}`,
      tone: 'warn',
      certainty: 'analysis',
      sticky: false,
      what: 'Brain is waiting — no actionable entry state.',
      why: reason,
      plan: 'Hold off. No new base entry while state is WAIT.',
      expect: 'A BUY/SELL brain state or a confirmed MT5 fill would change this.',
    });
  }

  if (state === 'BUY' || state === 'STRONG_BUY') {
    emit({
      kind: 'BUY_PREP',
      sourceKey: `prep:buy:${mode}:${opportunity}`,
      tone: 'buy',
      certainty: 'prediction',
      sticky: false,
      what: `Brain expects a long path (${state}). This is not an MT5 fill.`,
      why: `${reason} · ${confText(decision.confidence)}`,
      plan: mode === 'STACK' ? 'If Pine fires BUY, stacking into the shared basket may be justified.' : `Mode hint ${mode}.`,
      expect: 'Only a FILLED BUY / GRID_BUY ack from MT5 confirms a trade opened.',
    });
  }

  if (state === 'SELL' || state === 'STRONG_SELL') {
    emit({
      kind: 'SELL_PREP',
      sourceKey: `prep:sell:${mode}:${opportunity}`,
      tone: 'sell',
      certainty: 'prediction',
      sticky: false,
      what: `Brain expects a short path (${state}). This is not an MT5 fill.`,
      why: `${reason} · ${confText(decision.confidence)}`,
      plan: mode === 'STACK' ? 'If Pine fires SELL, stacking into the shared basket may be justified.' : `Mode hint ${mode}.`,
      expect: 'Only a FILLED SELL / GRID_SELL ack from MT5 confirms a trade opened.',
    });
  }

  if (state === 'RECOVERY' || mode === 'GRID') {
    emit({
      kind: 'GRID_RECOVERY',
      sourceKey: `grid:${state}:${mode}:${reason.slice(0, 40)}`,
      tone: 'warn',
      certainty: 'analysis',
      sticky: false,
      what: 'Basket under pressure / grid-recovery path is being evaluated.',
      why: reason,
      plan: 'Manage the open basket toward the collective target — no invented lot sizes.',
      expect: 'Watch basket P/L and MT5 basket-status updates for confirmed changes.',
    });
  }

  if (state === 'REVERSE' || opportunity.includes('REVERSAL')) {
    emit({
      kind: 'REVERSAL_WARNING',
      sourceKey: `rev:${state}:${opportunity}`,
      tone: 'warn',
      certainty: 'analysis',
      sticky: true,
      what: 'Reversal evidence appeared in brain output.',
      why: reason,
      plan: state === 'REVERSE' ? 'Brain hints flatten-then-flip if execution path confirms.' : 'Monitor for EXIT / reverse confirmation.',
      expect: 'No auto-close is claimed until MT5 reports EXIT fill or basket flat.',
    });
  }

  if (state === 'EXIT') {
    emit({
      kind: 'WAITING_CONFIRMATION',
      sourceKey: `exit-wait:${reason.slice(0, 40)}`,
      tone: 'warn',
      certainty: 'prediction',
      sticky: false,
      what: 'Brain wants a basket exit — not yet an MT5-confirmed close.',
      why: reason,
      plan: 'Await EXIT signal fill / basket flat from gateway.',
      expect: 'BASKET CLOSE notification fires only after confirmed flat or EXIT fill.',
    });
  }
}

export function ingestActivity(events: ActivityItem[]): void {
  if (!Array.isArray(events) || events.length === 0) {
    bootstrappedActivity = true;
    return;
  }

  const newestFirst = events.slice(0, 40);
  if (!bootstrappedActivity) {
    for (const item of newestFirst) {
      const id = String(item.event_id || '');
      const status = String(item.status || 'QUEUED');
      if (id) activityFingerprints.add(`${id}|${status}`);
    }
    bootstrappedActivity = true;
    return;
  }

  for (const item of [...newestFirst].reverse()) {
    const id = String(item.event_id || '');
    const status = String(item.status || 'QUEUED');
    const side = String(item.side || '').toUpperCase();
    const symbol = String(item.symbol || 'BTCUSD');
    const price = Number(item.price);
    const fingerprint = `${id}|${status}`;
    if (!id || activityFingerprints.has(fingerprint)) continue;
    activityFingerprints.add(fingerprint);
    if (activityFingerprints.size > 500) {
      activityFingerprints = new Set([...activityFingerprints].slice(-250));
    }

    const phase = phaseOf(status);
    const priceText = Number.isFinite(price) && price > 0 ? price.toFixed(2) : 'price n/a';
    const stamp = Number(item.updated_at || item.received_at || item.event_time || Date.now() / 1000);

    if (phase === 'queued' || phase === 'received' || phase === 'order_sent') {
      emit({
        kind: 'SIGNAL_PROPOSED',
        sourceKey: `sig:${fingerprint}`,
        tone: side.includes('SELL') ? 'sell' : side.includes('BUY') ? 'buy' : 'neutral',
        certainty: 'prediction',
        sticky: false,
        title: 'Signal on order path',
        what: `${side || 'SIGNAL'} ${symbol} @ ${priceText} — status ${status.replaceAll('_', ' ')}.`,
        why: 'Pine / gateway staged a signal. This is not a confirmed MT5 deal.',
        plan: 'EA must ack a FILLED status before a trade-opened notice.',
        expect: 'You may see RECEIVED / ORDER_SENT first; only FILLED means executed.',
      });
      continue;
    }

    if (phase === 'rejected') {
      emit({
        kind: 'ORDER_PATH',
        sourceKey: `rej:${fingerprint}`,
        tone: 'warn',
        certainty: 'confirmed',
        sticky: true,
        title: 'Order path rejected',
        what: `${side || 'SIGNAL'} ${symbol} rejected — ${status}.`,
        why: 'Gateway / EA returned a rejection or block status.',
        plan: 'No position is claimed from this event.',
        expect: 'Fix the rejection cause (spread, duplicate, risk, EA) before retrying.',
      });
      continue;
    }

    if (phase !== 'filled') continue;

    const isExit = side.includes('EXIT');
    const isGrid = side.includes('GRID');
    const isBuy = side.includes('BUY');
    const isSell = side.includes('SELL');

    if (isExit) {
      emit({
        kind: 'BASKET_CLOSE',
        sourceKey: `close-fill:${fingerprint}`,
        tone: 'warn',
        certainty: 'confirmed',
        sticky: false,
        what: `MT5 confirmed ${side} fill for ${symbol} @ ${priceText}.`,
        why: `Ack status ${status} at ${new Date(stamp * 1000).toLocaleTimeString()}.`,
        plan: 'Basket close path completed for this exit event.',
        expect: 'Confirm basket-status flips to flat for full exposure clear.',
      });
      continue;
    }

    if (isGrid) {
      emit({
        kind: 'STACK_APPROVED',
        sourceKey: `stack:${fingerprint}`,
        tone: isBuy ? 'buy' : 'sell',
        certainty: 'confirmed',
        sticky: false,
        what: `MT5 confirmed ${side} fill on ${symbol} @ ${priceText}.`,
        why: `Grid/stack leg filled — status ${status}. Lot size is only shown if basket-status reports it.`,
        plan: 'Shared basket exposure increased by this confirmed leg.',
        expect: 'Basket update will refresh floating P/L and lots from MT5 status.',
      });
      continue;
    }

    if (isBuy || isSell) {
      emit({
        kind: 'TRADE_OPENED',
        sourceKey: `fill:${fingerprint}`,
        tone: isBuy ? 'buy' : 'sell',
        certainty: 'confirmed',
        sticky: false,
        what: `MT5 confirmed ${side} deal on ${symbol} @ ${priceText}.`,
        why: `Fill ack ${status} (event ${id}).`,
        plan: 'Position is live in the shared basket after this confirmed fill.',
        expect: 'Lot / P/L come from basket-status when the EA reports them — not invented here.',
      });
    }
  }
}

export function ingestBasket(basket: BasketSnap | null): void {
  if (!basket) {
    if (prevBasketLive === 'live') {
      emit({
        kind: 'BASKET_CLOSE',
        sourceKey: `basket-null:${Date.now()}`,
        tone: 'warn',
        certainty: 'confirmed',
        sticky: false,
        what: 'Basket status cleared — no open basket payload from EA.',
        why: 'Gateway returned basket null / flat payload.',
        plan: 'Treat exposure as flat until a new LIVE basket-status arrives.',
        expect: 'New entries only after confirmed fills.',
      });
    }
    prevBasketLive = 'flat';
    return;
  }

  if (basket.flat) {
    if (prevBasketLive === 'live') {
      const pl = basket.floating_pl;
      emit({
        kind: 'BASKET_CLOSE',
        sourceKey: `basket-flat:${basket.received_at ?? Date.now()}`,
        tone: 'warn',
        certainty: 'confirmed',
        sticky: false,
        what: 'MT5 basket-status reports FLAT — no open positions.',
        why: pl == null ? 'Flat flag from EA basket-status.' : `Last reported floating P/L ${pl.toFixed(2)}${basket.currency ? ` ${basket.currency}` : ''}.`,
        plan: 'Collective basket is closed.',
        expect: 'Stand by for the next confirmed fill before any open exposure.',
      });
    }
    prevBasketLive = 'flat';
    lastBasketKey = 'flat';
    return;
  }

  const side = String(basket.side || '').toUpperCase();
  const lots = basket.total_lots == null ? 'n/a' : String(basket.total_lots);
  const positions = basket.position_count ?? 0;
  const pl = basket.floating_pl;
  const plText = pl == null ? 'P/L n/a' : `${pl.toFixed(2)}${basket.currency ? ` ${basket.currency}` : ''}`;
  const key = `live:${side}:${positions}:${lots}:${plText}:${basket.basket_tp ?? ''}:${basket.tp_distance ?? ''}`;
  const wasLive = prevBasketLive === 'live';
  prevBasketLive = 'live';

  if (key !== lastBasketKey) {
    lastBasketKey = key;
    emit({
      kind: 'BASKET_UPDATE',
      sourceKey: `basket:${key}`,
      tone: side.includes('SELL') ? 'sell' : side.includes('BUY') ? 'buy' : 'neutral',
      certainty: 'confirmed',
      sticky: false,
      what: wasLive
        ? `Basket LIVE ${side || 'n/a'} · ${positions} leg(s) · lots ${lots} · floating ${plText}.`
        : `Basket opened / reported LIVE ${side || 'n/a'} · ${positions} leg(s) · lots ${lots}.`,
      why: 'Payload from EA `/basket-status` (confirmed broker-side snapshot).',
      plan: basket.basket_tp == null
        ? 'Collective exit when configured basket target is reached.'
        : `Basket target ${Number(basket.basket_tp).toFixed(2)}${basket.tp_distance == null ? '' : ` · distance ${Number(basket.tp_distance).toFixed(2)}`}.`,
      expect: 'P/L and lots update only when EA posts a fresh basket-status.',
    });
  }

  if (
    basket.hard_distance != null &&
    Number.isFinite(basket.hard_distance) &&
    Math.abs(Number(basket.hard_distance)) <= 50
  ) {
    emit({
      kind: 'RISK_WARNING',
      sourceKey: `risk:hard:${basket.hard_stop ?? ''}:${basket.hard_distance}`,
      tone: 'warn',
      certainty: 'confirmed',
      sticky: true,
      what: `Hard-stop distance ${Number(basket.hard_distance).toFixed(2)} — approaching configured limit.`,
      why: 'EA basket-status hard_distance field.',
      plan: 'Risk path may force basket protection — no invented actions.',
      expect: 'Watch for EXIT fills or flat basket-status.',
    });
  }
}

export function ingestLink(snap: LinkSnap): void {
  const key = `${snap.bridgeOk ? 1 : 0}|${snap.gatewayOk ? 1 : 0}|${snap.eaConnected === null ? 'x' : snap.eaConnected ? 1 : 0}`;
  if (key === lastLinkKey) return;
  const prev = lastLinkKey;
  lastLinkKey = key;
  if (!prev) return;

  if (!snap.bridgeOk || !snap.gatewayOk) {
    emit({
      kind: 'CONNECTION_WARNING',
      sourceKey: `link:down:${key}`,
      tone: 'warn',
      certainty: 'confirmed',
      sticky: true,
      what: !snap.bridgeOk ? 'PU Prime MT5 bridge / quote feed unreachable.' : 'Execution gateway unreachable.',
      why: 'Dashboard health poll failed or returned offline.',
      plan: 'Trading UI will not invent fills while disconnected.',
      expect: 'Reconnect bridge/gateway; sticky warning stays until you dismiss or link recovers.',
    });
    return;
  }

  if (snap.eaConnected === false) {
    emit({
      kind: 'CONNECTION_WARNING',
      sourceKey: `link:ea:${key}`,
      tone: 'warn',
      certainty: 'confirmed',
      sticky: true,
      what: 'EA heartbeat missing — Expert Advisor not running or not polling.',
      why: 'Gateway health reports ea_connected=false.',
      plan: 'Signals may queue but will not fill without EA.',
      expect: 'Start the PU Prime demo EA; warning clears on heartbeat.',
    });
  }
}

export function ingestSpreadRisk(spread: number, gateUsd: number): void {
  if (!Number.isFinite(spread)) return;
  if (spread <= gateUsd) return;
  emit({
    kind: 'RISK_WARNING',
    sourceKey: `risk:spread:${spread.toFixed(1)}`,
    tone: 'warn',
    certainty: 'confirmed',
    sticky: true,
    what: `Spread ${spread.toFixed(2)} USD exceeds EA gate ${gateUsd} USD.`,
    why: 'Live quote spread vs configured broker entry gate.',
    plan: 'EA rejects new entries while spread is wide.',
    expect: 'Entries resume only when spread compresses under the gate.',
  });
}

export function mountNotifications(): void {
  const island = $('dynamic-island');
  const bell = $('notify-bell');
  const panel = $('notify-history');
  const closeBtn = $('notify-history-close');
  const soundToggle = $('notify-sound-toggle');
  const dismissBtn = $('island-dismiss');

  island?.addEventListener('click', event => {
    const target = event.target as HTMLElement | null;
    if (target?.closest('.island-dismiss')) return;
    const next = !expanded;
    setIslandExpanded(next);
    window.clearTimeout(islandCompactTimer);
    window.clearTimeout(islandHideTimer);
    if (next && island?.dataset.sticky !== '1') {
      islandCompactTimer = window.setTimeout(() => setIslandExpanded(false), COMPACT_MS);
      islandHideTimer = window.setTimeout(() => hideIsland(), HIDE_MS);
    }
  });

  dismissBtn?.addEventListener('click', event => {
    event.stopPropagation();
    if (island) island.dataset.sticky = '0';
    hideIsland();
  });

  bell?.addEventListener('click', () => {
    const open = panel?.getAttribute('aria-hidden') !== 'false';
    panel?.setAttribute('aria-hidden', open ? 'false' : 'true');
    panel?.classList.toggle('is-open', open);
    bell.setAttribute('aria-expanded', open ? 'true' : 'false');
    if (open) renderHistory();
  });

  closeBtn?.addEventListener('click', () => {
    panel?.setAttribute('aria-hidden', 'true');
    panel?.classList.remove('is-open');
    bell?.setAttribute('aria-expanded', 'false');
  });

  soundToggle?.addEventListener('change', () => {
    soundEnabled = Boolean((soundToggle as HTMLInputElement).checked);
  });

  renderHistory();
  updateBellBadge();
}
