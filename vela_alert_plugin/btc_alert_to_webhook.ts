/**
 * Minimal Vela plugin: POST BTCUSD alerts to the local Python webhook.
 *
 * Verified capability basis (installed skills):
 * - @luxalgo/vela/plugin registerWidgetAction / registerWidgetAttachment
 * - browser fetch to localhost
 * - drawing valueAt for level comparison (optional host logic)
 *
 * Not claimed: hosted Vela webhook product, exchange footprint stream.
 */
import { msg, registerIcon, registerWidgetAction } from '@luxalgo/vela/plugin';

const WEBHOOK_URL = 'http://127.0.0.1:8787/alert';
const SYMBOL = 'BTCUSD';

registerIcon(
  'btc-vela-alert',
  '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.2"><circle cx="8" cy="8" r="5"/><path d="M8 5v3l2 1"/></svg>',
);

async function postAlert(side: 'BUY' | 'SELL', price: number, secret?: string): Promise<void> {
  const event_id = `vela-${Date.now()}-${Math.random().toString(16).slice(2, 8)}`;
  const event_time = Date.now() / 1000;
  const bodyObj = {
    event_id,
    source: 'vela_plugin',
    symbol: SYMBOL,
    side,
    event_time,
    price,
    venue: 'vela_browser',
    order_flow_label: 'estimated_or_unavailable_unless_provider_documented',
  };
  const body = JSON.stringify(bodyObj);
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    'X-Vela-Timestamp': String(event_time),
  };
  if (secret) {
    const enc = new TextEncoder();
    const key = await crypto.subtle.importKey(
      'raw',
      enc.encode(secret),
      { name: 'HMAC', hash: 'SHA-256' },
      false,
      ['sign'],
    );
    const sig = await crypto.subtle.sign('HMAC', key, enc.encode(body));
    const hex = [...new Uint8Array(sig)].map((b) => b.toString(16).padStart(2, '0')).join('');
    headers['X-Vela-Signature'] = `sha256=${hex}`;
  }
  const res = await fetch(WEBHOOK_URL, { method: 'POST', headers, body });
  if (!res.ok) {
    console.warn('BTC Vela webhook rejected', await res.text());
  }
}

registerWidgetAction({
  id: 'btc.vela.alert-buy',
  target: 'topbar',
  label: msg('btc.vela.alert-buy', 'Signal BUY → bridge'),
  icon: 'btc-vela-alert',
  order: 50,
  when: (ctx) => (ctx.symbol || '').toUpperCase().includes('BTC'),
  run: async (ctx) => {
    const price = ctx.pointer?.price ?? 0;
    await postAlert('BUY', Number(price) || 0, (globalThis as { VELA_WEBHOOK_SECRET?: string }).VELA_WEBHOOK_SECRET);
  },
});

registerWidgetAction({
  id: 'btc.vela.alert-sell',
  target: 'topbar',
  label: msg('btc.vela.alert-sell', 'Signal SELL → bridge'),
  icon: 'btc-vela-alert',
  order: 51,
  when: (ctx) => (ctx.symbol || '').toUpperCase().includes('BTC'),
  run: async (ctx) => {
    const price = ctx.pointer?.price ?? 0;
    await postAlert('SELL', Number(price) || 0, (globalThis as { VELA_WEBHOOK_SECRET?: string }).VELA_WEBHOOK_SECRET);
  },
});
