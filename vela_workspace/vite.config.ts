import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vite';

const gatewayTokenPath = fileURLToPath(new URL('../.gateway_token', import.meta.url));
let gatewayToken = process.env.VELA_EXECUTION_GATEWAY_TOKEN?.trim() || '';
try {
  if (!gatewayToken) gatewayToken = readFileSync(gatewayTokenPath, 'utf8').trim();
} catch {
  // Fail closed: the gateway will reject requests until a local token is configured.
}

const tickmillGatewayTokenPath = fileURLToPath(
  new URL('../../BTC_VELA_TICKMILL_DEMO/.gateway_token', import.meta.url),
);
let tickmillGatewayToken = '';
try {
  tickmillGatewayToken = readFileSync(tickmillGatewayTokenPath, 'utf8').trim();
} catch {
  // Tickmill health remains unavailable unless its own gateway token can be loaded.
}

const localProxy = {
  '/bridge': {
    target: 'http://127.0.0.1:8787',
    changeOrigin: true,
    rewrite: (path: string) => path.replace(new RegExp('^/bridge'), ''),
    timeout: 0,
    proxyTimeout: 0,
    configure: (proxy: any) => {
      proxy.on('proxyRes', (proxyRes: any, req: any) => {
        if (String(req.url || '').includes('/stream')) {
          proxyRes.headers['cache-control'] = 'no-cache';
          proxyRes.headers['x-accel-buffering'] = 'no';
        }
      });
    },
  },
  '/exec': {
    target: 'http://127.0.0.1:8788',
    changeOrigin: true,
    rewrite: (path: string) => path.replace(new RegExp('^/exec'), ''),
    configure: (proxy: any) => {
      proxy.on('proxyReq', (proxyReq: any) => {
        if (gatewayToken) proxyReq.setHeader('X-Bridge-Key', gatewayToken);
      });
    },
  },
  // Read-only telemetry for the independently running Tickmill terminal.
  // No execution routes are exposed through this proxy.
  // Read-only status route: every request is rewritten to GET /health on Tickmill gateway.
  '/tickmill-exec-health': {
    target: 'http://127.0.0.1:8791',
    changeOrigin: true,
    rewrite: () => '/health',
    configure: (proxy: any) => {
      proxy.on('proxyReq', (proxyReq: any) => {
        if (tickmillGatewayToken) proxyReq.setHeader('X-Bridge-Key', tickmillGatewayToken);
      });
    },
  },
  '/tickmill-bridge': {
    target: 'http://127.0.0.1:8790',
    changeOrigin: true,
    rewrite: (path: string) => path.replace(new RegExp('^/tickmill-bridge'), ''),
    timeout: 0,
    proxyTimeout: 0,
  },
  // Tickmill's own low-latency feed; selected only after DEMO terminal discovery.
  '/tickmill-ws-live': {
    target: 'ws://127.0.0.1:8792',
    ws: true,
    changeOrigin: true,
    rewrite: (path: string) => path.replace(new RegExp('^/tickmill-ws-live'), ''),
  },
  '/ws-live': {
    target: 'ws://127.0.0.1:8789',
    ws: true,
    changeOrigin: true,
    rewrite: (path: string) => path.replace(new RegExp('^/ws-live'), ''),
  },
};

export default defineConfig({
  server: {
    host: '0.0.0.0',
    proxy: localProxy,
  },
  preview: {
    host: '0.0.0.0',
    proxy: localProxy,
  },
  build: {
    chunkSizeWarningLimit: 1800,
    rollupOptions: {
      output: {
        manualChunks(id) {
          const match = id.match(new RegExp('node_modules/((?:@[^/]+/)?[^/]+)'));
          if (!match || id.includes('/node_modules/@zag-js/toggle-group/')) return;
          return 'vendor-' + match[1].replace('@', '').replace('/', '-');
        },
      },
    },
  },
});

