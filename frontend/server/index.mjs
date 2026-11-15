import { createServer } from 'node:http';
import { randomBytes, createHmac, timingSafeEqual } from 'node:crypto';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { extname, resolve, sep } from 'node:path';
import { stat, readFile } from 'node:fs/promises';
import { openStore } from './store.mjs';
import { HttpError, demoHandlers } from './demo.mjs';
import { projectApi } from './project-api.mjs';

const publicDir = fileURLToPath(new URL('../public/', import.meta.url));
const mime = {
  '.html': 'text/html; charset=utf-8', '.css': 'text/css; charset=utf-8', '.js': 'text/javascript; charset=utf-8',
  '.woff2': 'font/woff2', '.png': 'image/png', '.webp': 'image/webp', '.jpg': 'image/jpeg', '.svg': 'image/svg+xml', '.ico': 'image/x-icon'
};

async function payload(req) {
  if (req.headers['content-type']?.split(';', 1)[0] !== 'application/json') throw new HttpError(415, 'json_required');
  let size = 0;
  const parts = [];
  for await (const part of req) {
    size += part.length;
    if (size > 16000) throw new HttpError(413, 'body_too_large');
    parts.push(part);
  }
  try {
    const body = JSON.parse(Buffer.concat(parts));
    if (!body || typeof body !== 'object' || Array.isArray(body)) throw new Error();
    return body;
  } catch { throw new HttpError(400, 'invalid_json'); }
}
function json(res, code, body, headers = {}) {
  res.writeHead(code, { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store', ...headers });
  res.end(JSON.stringify(body));
}
function equal(a, b) {
  const aBytes = Buffer.from(a), bBytes = Buffer.from(b);
  return aBytes.length === bBytes.length && timingSafeEqual(aBytes, bBytes);
}
const envNumber = (value, fallback, min, max) => {
  if (value === undefined || value === '') return fallback;
  const n = Number(value);
  if (!Number.isSafeInteger(n) || n < min || n > max) throw new Error('Invalid number in environment');
  return n;
};

export async function createApp(env = process.env) {
  const mode = env.PROJECT_API_URL ? 'live' : 'demo';
  const delay = envNumber(env.DEMO_DELAY_MS, 850, 0, 30000);
  const timeout = envNumber(env.PROJECT_API_TIMEOUT_MS, 25000, 100, 27000);
  const maxChars = 2000;
  const reviewKey = env.REVIEW_ACCESS_KEY || randomBytes(7).toString('hex');
  const secret = randomBytes(32);
  const tokenAge = 90 * 60;
  const trackAuth = new Map();
  const sign = value => createHmac('sha256', secret).update(value).digest('base64url');
  const contract = env.PROJECT_API_CONTRACT || 'draft';
  if (mode === 'live' && !['draft','extended'].includes(contract)) throw new Error('Unknown PROJECT_API_CONTRACT');
  const handlers = mode === 'demo'
    ? demoHandlers(await openStore(resolve(env.DEMO_DATA_FILE || '.local/demo-data.json')), delay)
    : projectApi(env.PROJECT_API_URL, contract, timeout, env.PROJECT_API_REVIEW_TOKEN);
  function reviewAuthorized(req) {
    const token = req.headers.cookie?.match(/(?:^|;\s*)energytool_review=([0-9]+\.[a-zA-Z0-9_-]+)/)?.[1];
    if (!token) return false;
    const [expires, signature] = token.split('.');
    return Number(expires) > Date.now() && equal(sign(expires), signature);
  }
  function sameOrigin(req) {
    if (req.headers['sec-fetch-site'] === 'cross-site') return false;
    if (!req.headers.origin) return true;
    try { return new URL(req.headers.origin).host === req.headers.host; }
    catch { return false; }
  }

  async function api(req, res, path) {
    if (req.method === 'GET' && path === '/api/config') {
      return json(res, 200, { mode, max_message_chars: maxChars });
    }
    if (req.method === 'GET' && path === '/api/review') {
      if (!reviewAuthorized(req)) throw new HttpError(401, 'review_locked');
      return json(res, 200, await handlers.review());
    }
    if (req.method !== 'POST') throw new HttpError(404, 'not_found');
    if (!sameOrigin(req)) throw new HttpError(403, 'invalid_origin');
    const body = await payload(req);
    if (path === '/api/review/login') {
      const address = req.socket.remoteAddress;
      const stamp = Date.now();
      for (const [key, entry] of trackAuth) if (entry.until < stamp) trackAuth.delete(key);
      const current = trackAuth.get(address) || { count: 0, until: stamp + 60000 };
      if (current.count >= 10) throw new HttpError(429, 'rate_limit');
      if (typeof body.key !== 'string' || !equal(body.key.trim(), reviewKey)) {
        trackAuth.set(address, { ...current, count: current.count + 1 });
        throw new HttpError(401, 'review_locked');
      }
      trackAuth.delete(address);
      const exp = String(stamp + tokenAge * 1000);
      return json(res, 200, { status: 'ok' }, {
        'Set-Cookie': 'energytool_review=' + exp + '.' + sign(exp) + '; Path=/api/review; HttpOnly; SameSite=Strict; Max-Age=' + tokenAge + (req.socket.encrypted ? '; Secure' : '')
      });
    }
    if (path === '/api/review/logout') {
      return json(res, 200, { status: 'ok' }, {
        'Set-Cookie': 'energytool_review=; Path=/api/review; HttpOnly; SameSite=Strict; Max-Age=0'
      });
    }
    if (path === '/api/chat') {
      if (typeof body.text !== 'string' || !body.text.trim()) throw new HttpError(400, 'invalid_text');
      if (body.text.length > maxChars) throw new HttpError(400, 'text_too_long');
      if (typeof body.client_token !== 'string' || !/^[a-zA-Z0-9_-]{1,100}$/.test(body.client_token)) throw new HttpError(400, 'invalid_request');
      return json(res, 200, await handlers.chat(body, performance.now()));
    }
    if (path === '/api/chat/history' || path === '/api/chat/history/delete') {
      const { client_token, session_id } = body;
      if (typeof client_token !== 'string' || !/^[a-zA-Z0-9_-]{1,100}$/.test(client_token)) {
        throw new HttpError(400, 'invalid_request');
      }
      if (path.endsWith('/delete')) {
        if (typeof session_id !== 'string' || !/^[a-zA-Z0-9_-]{1,100}$/.test(session_id)) {
          throw new HttpError(400, 'invalid_request');
        }
        return json(res, 200, await handlers.deleteChat({ client_token, session_id }));
      }
      return json(res, 200, await handlers.history({ client_token, session_id }));
    }
    if (path === '/api/lead' || path === '/api/lead/cancel') {
      return json(res, 200, await handlers.lead(body, path.endsWith('/cancel')));
    }
    throw new HttpError(404, 'not_found');
  }

  const server = createServer(async (req, res) => {
    res.setHeader('X-Content-Type-Options', 'nosniff');
    res.setHeader('Referrer-Policy', 'no-referrer');
    res.setHeader('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'");
    try {
      const path = decodeURIComponent(new URL(req.url, 'http://localhost').pathname);
      if (path.startsWith('/api/')) return await api(req, res, path);
      if (!['GET','HEAD'].includes(req.method)) throw new HttpError(405, 'method_not_allowed');
      const filename = path === '/' ? 'index.html' : ['/review', '/review/'].includes(path) ? 'review.html' : '.' + path;
      const file = resolve(publicDir, filename);
      const contentType = mime[extname(file)];
      if (!file.startsWith(resolve(publicDir) + sep) || !contentType) throw new HttpError(404, 'not_found');
      let meta;
      try { meta = await stat(file); } catch { throw new HttpError(404, 'not_found'); }
      if (!meta.isFile()) throw new HttpError(404, 'not_found');
      const content = req.method === 'GET' ? await readFile(file) : undefined;
      res.writeHead(200, { 'Content-Type': contentType, 'Content-Length': meta.size, 'Cache-Control': path.startsWith('/assets/') ? 'public, max-age=3600' : 'no-cache' });
      res.end(content);
    } catch (error) {
      if (res.headersSent || res.destroyed) return;
      if (error instanceof HttpError) json(res, error.status, { error: { code: error.code } });
      else if (error instanceof URIError) json(res, 400, { error: { code: 'bad_path' } });
      else json(res, 500, { error: { code: 'server_error' } });
    }
  });
  return { server, mode, reviewKey };
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  try { process.loadEnvFile(fileURLToPath(new URL('../../.env', import.meta.url))); }
  catch (error) { if (error.code !== 'ENOENT') throw error; }
  const { server, mode, reviewKey } = await createApp();
  const port = envNumber(process.env.PORT, 3000, 1, 65535);
  server.listen(port, process.env.HOST || '127.0.0.1', () => {
    console.log('EnergyTool: http://localhost:' + port + '/ (' + (mode === 'live' ? 'API команды' : 'локальная демонстрация') + ')');
    console.log('Экран жюри: http://localhost:' + port + '/review');
    if (!process.env.REVIEW_ACCESS_KEY) console.log('Временный код жюри: ' + reviewKey);
  });
}
