// Local end-to-end gateway: the sandbox frontend, Guppy and Analysis behind
// real Gen3 Fence, Arborist and IndexD containers.
//
// It replaces the synthetic identity service for authorization tests only.
// Every proxied request carries the real Fence access token of the selected
// test user (TOKENS_DIR/<user>). Switch users with GET /e2e/as/<user>.
// Upstreams are limited to compose services.
import http from 'node:http';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

const origin = (name, value) => {
  const url = new URL(value);
  if (url.protocol !== 'http:' || !['localhost', '127.0.0.1', name].includes(url.hostname)
      || url.pathname !== '/' || url.username || url.password) throw new Error(`Invalid ${name} origin`);
  return url.origin;
};
const targets = {
  fence: origin('fence', process.env.FENCE_ORIGIN || 'http://fence:8080'),
  arborist: origin('arborist', process.env.ARBORIST_ORIGIN || 'http://arborist:8080'),
  indexd: origin('indexd', process.env.INDEXD_ORIGIN || 'http://indexd:8080'),
  frontend: origin('frontend', process.env.FRONTEND_ORIGIN || 'http://frontend:3000'),
  guppy: origin('guppy', process.env.GUPPY_ORIGIN || 'http://guppy:8080'),
  analysis: origin('analysis', process.env.ANALYSIS_ORIGIN || 'http://analysis:8000'),
};
const tokensDir = process.env.TOKENS_DIR || '/tokens';
let user = process.env.E2E_USER || 'alice';
const token = () => readFileSync(join(tokensDir, user), 'utf8').trim();

const terms = { id: 1, version: 'synthetic-v1', effective_at: '2026-01-01T00:00:00Z', terms_url: null,
  terms_content: 'Synthetic demonstration data only.', content_format: 'plain_text' };
const json = (res, value, status = 200) => {
  res.writeHead(status, { 'content-type': 'application/json', 'cache-control': 'no-store' });
  res.end(JSON.stringify(value));
};

// [prefix, target, prefix to strip, prefix to add]
const routes = [
  ['/user/', 'fence', '/user', ''],
  ['/authz/', 'arborist', '/authz', '/auth'],
  ['/auth/', 'arborist', '', ''],
  ['/index/', 'indexd', '/index', ''],
  ['/guppy/', 'guppy', '/guppy', ''],
  ['/analysis/', 'analysis', '', ''],
];

http.createServer((req, res) => {
  let url;
  try { url = new URL(req.url, 'http://gateway.invalid'); } catch { return json(res, { error: 'invalid path' }, 400); }
  const path = url.pathname;
  const as = path.match(/^\/e2e\/as\/([a-z]+)$/);
  if (as) {
    try { readFileSync(join(tokensDir, as[1])); } catch { return json(res, { error: `no token for ${as[1]}` }, 404); }
    user = as[1];
    return json(res, { user });
  }
  if (path === '/e2e/whoami') return json(res, { user });
  // The revproxy's own health check, which the frontend polls.
  if (path === '/_status' || path === '/sandbox/status') return json(res, { status: 'OK' });
  if (path.startsWith('/analysis/v0/terms/')) {
    if (path.endsWith('/current')) return json(res, terms);
    if (path.endsWith('/status')) return json(res, { has_accepted_latest_terms: true, current_terms: terms });
    return json(res, { accepted: true, has_accepted_latest_terms: true, terms_version_id: 1 });
  }
  if (path.startsWith('/lw-workspace/')) return json(res, { status: 'Stopped' });
  if (path.startsWith('/protein-paint/')) return json(res, { error: 'ProteinPaint is not part of this test stack' }, 404);

  const [, name, strip, add] = routes.find(([prefix]) => path.startsWith(prefix)) || ['', 'frontend', '', ''];
  let destination;
  try { destination = new URL(add + req.url.slice(strip.length), targets[name]); } catch { destination = null; }
  // A path such as //host/x would resolve to another origin; never send it a token.
  if (!destination || destination.origin !== targets[name]) return json(res, { error: 'invalid path' }, 400);
  let bearer;
  try { bearer = token(); } catch { return json(res, { error: `no token for ${user}` }, 500); }
  const headers = { ...req.headers, host: destination.host, authorization: `Bearer ${bearer}`,
    cookie: `access_token=${bearer}`, 'x-forwarded-host': req.headers.host, 'x-forwarded-proto': 'http' };
  const upstream = http.request(destination, { method: req.method, headers }, (response) => {
    const responseHeaders = { ...response.headers };
    delete responseHeaders['set-cookie'];
    res.writeHead(response.statusCode || 502, responseHeaders);
    response.pipe(res);
  });
  upstream.setTimeout(180000, () => upstream.destroy());
  upstream.on('error', () => { if (!res.headersSent) json(res, { error: `${name} unavailable` }, 502); else res.destroy(); });
  req.pipe(upstream);
}).listen(Number(process.env.PORT || 8080), '0.0.0.0');
