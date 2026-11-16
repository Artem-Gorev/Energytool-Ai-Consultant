import test from 'node:test';
import assert from 'node:assert/strict';
import { once } from 'node:events';
import { createServer } from 'node:http';
import { mkdtemp, readFile, rm } from 'node:fs/promises';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import { createApp } from '../../frontend/server/index.mjs';

async function serve(server, t) {
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  t.after(() => new Promise(resolve => server.close(resolve)));
  return 'http://127.0.0.1:' + server.address().port;
}
function client(base, token = 'a') {
  let turn = 0;
  async function send(path, body, extra = {}) {
    const headers = body === undefined ? {} : { 'Content-Type': 'application/json' };
    const res = await fetch(base + '/api' + path, { ...extra, headers: { ...headers, ...extra.headers }, method: body === undefined ? 'GET' : 'POST', body: body === undefined ? undefined : JSON.stringify(body) });
    return { res, data: await res.json() };
  }
  const say = (text, session_id = null, conversation_id = 'main', request_id = 'turn-' + ++turn) => send('/chat', { session_id, conversation_id, request_id, client_token: token, text });
  const lead = (session_id, phone, request_id = 'lead-1') => send('/lead', { client_token: token, session_id, phone, request_id });
  return { send, say, lead };
}

test('Consultation keeps context, the preview is server-protected, and retries create one lead', async t => {
  const tmp = await mkdtemp(join(tmpdir(), 'energytool-tests-'));
  t.after(() => rm(tmp, { recursive: true, force: true }));
  const file = join(tmp, 'records.json');
  const { server } = await createApp({ DEMO_DATA_FILE: file, DEMO_DELAY_MS: '1', REVIEW_ACCESS_KEY: 'qa' });
  const base = await serve(server, t);
  const { send, say, lead } = client(base);

  assert.equal((await send('/review')).res.status, 401);
  assert.equal((await send('/review/login', { key: 'wrong' })).res.status, 401);
  const login = await send('/review/login', { key: 'qa' });
  const cookieHeader = login.res.headers.get('set-cookie');
  assert.match(cookieHeader, /HttpOnly/);
  const cookie = cookieHeader.split(';')[0];
  assert.deepEqual((await send('/review', undefined, { headers: { cookie } })).data, { sessions: [], leads: [] });
  assert.equal((await say('   ')).res.status, 400);

  const created = await say('Как найти потери электроэнергии на предприятии?', null, 'main', 'same-turn');
  assert.match(created.data.answer, /на вводе/);
  assert.equal(created.data.debug.search, 'not_used');
  const repeated = await say('Как найти потери электроэнергии на предприятии?', null, 'main', 'same-turn');
  assert.deepEqual(repeated.data, created.data);
  const id = created.data.session_id;
  assert.equal((await client(base, 'b').say('Чужой диалог', id)).res.status, 410);
  const clarifier = await say('Приборы на вводе и на трёх линиях, показания есть за октябрь.', id);
  assert.equal(clarifier.data.session_id, id);
  assert.equal(clarifier.data.action.type, 'offer_lead');
  assert.equal(clarifier.data.debug.search, 'simulated');
  assert.ok(clarifier.data.debug.sources.length);
  const topic = await say('Другой вопрос: как организовать учёт в СНТ?', id);
  assert.match(topic.data.answer, /Сколько участков/);
  await say('82 участка, собираем данные вручную.', id);
  const consent = await say('Хочу оставить заявку', id);
  assert.equal(consent.data.action.type, 'open_lead_form');
  assert.equal((await lead(id, '123')).res.status, 422);
  const pair = await Promise.all([lead(id, '+7 (000) 000-00-00'), lead(id, '+7 (000) 000-00-00')]);
  assert.equal(pair[0].data.status, 'created');
  assert.deepEqual(pair[0].data, pair[1].data);
  assert.deepEqual((await lead(id, '+7 (000) 000-00-00', 'lead-new')).data, pair[0].data);

  const noLead = await say('Погода завтра?', null, 'new');
  assert.notEqual(noLead.data.session_id, id);
  assert.match(noLead.data.answer, /Я помогаю/);
  const history = await send('/chat/history', { client_token: 'a' });
  assert.deepEqual(history.data.sessions.map(chat => chat.id), [noLead.data.session_id, id]);
  assert.equal(history.data.sessions[1].title, 'Как найти потери электроэнергии на предприятии?');
  assert.deepEqual((await send('/chat/history', { client_token: 'b' })).data.sessions, []);
  assert.equal((await send('/chat/history', { client_token: 'b', session_id: id })).res.status, 410);
  const restored = (await send('/chat/history', { client_token: 'a', session_id: id })).data.session;
  assert.ok(restored.messages.every(message => Number.isFinite(Date.parse(message.created_at))));
  assert.equal(restored.action.lead_id, pair[0].data.lead_id);
  assert.equal(restored.messages.find(message => message.id === restored.action.message_id).text, 'Заявка оформлена.');
  assert.equal(restored.contact, undefined);
  const { data } = await send('/review', undefined, { headers: { cookie } });
  assert.equal(data.sessions.length, 2);
  assert.equal(data.leads.length, 1);
  assert.equal(data.leads[0].summary.need, 'Наладить сбор показаний в СНТ');
  assert.doesNotMatch(data.leads[0].summary.context, /потери|трёх линиях/);
  assert.equal(data.leads[0].contact.phone, '+70000000000');
  assert.equal(data.leads[0].contact.name, '');
  assert.equal(data.sessions.find(x => x.id === noLead.data.session_id).lead_id, null);
  const transcript = data.sessions.find(x => x.id === id).messages;
  assert.equal(transcript.filter(x => x.text === 'Заявка оформлена.').length, 1);
  assert.equal(transcript.filter(x => /^Как найти потери/.test(x.text)).length, 1);
  assert.match(await readFile(file, 'utf8'), /Наладить сбор показаний в СНТ/);
});

test('Cancel works after a topic change and phone in the conversation produces a structured confirmation', async t => {
  const tmp = await mkdtemp(join(tmpdir(), 'energytool-tests-'));
  t.after(() => rm(tmp, { recursive: true, force: true }));
  const { server } = await createApp({ DEMO_DATA_FILE: join(tmp,'records.json'), DEMO_DELAY_MS:'0' });
  const base = await serve(server,t);
  const { say, send, lead } = client(base);
  const open = await say('Хочу оформить заявку');
  const id = open.data.session_id;
  assert.equal(open.data.action.type, 'open_lead_form');
  await say('Почему выросли расходы на электроэнергию?', id);
  const cancel = await send('/lead/cancel', { client_token:'a', session_id:id, request_id:'cancel-1' });
  assert.equal(cancel.data.status, 'cancelled');
  assert.equal((await lead(id, '+7 (000) 000-00-00')).res.status, 409);
  await say('Хочу оставить заявку', id);
  const provided = await say('8 (000) 000-00-00', id);
  assert.equal(provided.data.action.type, 'lead_created');
  assert.ok(provided.data.action.lead_id);
});

test('Owners can remove a chat from history without losing its submitted lead or restoring it through retries', async t => {
  const tmp = await mkdtemp(join(tmpdir(), 'energytool-tests-'));
  t.after(() => rm(tmp, { recursive: true, force: true }));
  const env = { DEMO_DATA_FILE: join(tmp, 'records.json'), DEMO_DELAY_MS: '0', REVIEW_ACCESS_KEY: 'qa' };
  const base = await serve((await createApp(env)).server, t);
  const { send, say, lead } = client(base);
  const created = await say('Хочу оставить заявку', null, 'main', 'original');
  const id = created.data.session_id;
  const submitted = await lead(id, '+7 (000) 000-00-00');
  assert.equal(submitted.data.status, 'created');
  const other = await say('Как найти потери электроэнергии?', null, 'other');
  const route = '/chat/history/delete';
  const ownChat = { client_token: 'a', session_id: id };

  assert.equal((await send(route, { ...ownChat, client_token: 'b' })).res.status, 410);
  assert.equal((await send('/chat/history', ownChat)).res.status, 200);
  assert.deepEqual((await send(route, ownChat)).data, { status: 'deleted' });
  assert.deepEqual((await send(route, ownChat)).data, { status: 'deleted' });
  assert.equal((await say('Хочу оставить заявку', null, 'main', 'original')).res.status, 410);
  assert.equal((await say('Продолжить', null, 'main')).res.status, 410);
  assert.equal((await say('Продолжить', id)).res.status, 410);

  const reopened = client(await serve((await createApp(env)).server, t));
  const history = await reopened.send('/chat/history', { client_token: 'a' });
  assert.deepEqual(history.data.sessions.map(chat => chat.id), [other.data.session_id]);
  assert.equal((await reopened.send('/chat/history', ownChat)).res.status, 410);
  const login = await reopened.send('/review/login', { key: 'qa' });
  const cookie = login.res.headers.get('set-cookie').split(';')[0];
  const review = await reopened.send('/review', undefined, { headers: { cookie } });
  assert.ok(review.data.sessions.find(session => session.id === id)?.messages.length);
  assert.equal(review.data.leads.find(item => item.session_id === id)?.id, submitted.data.lead_id);
});

test('Draft upstream receives only the documented fields; history and contacts cannot fall back to demo', async t => {
  const sent = [];
  const upstream = await serve(createServer(async (req, res) => {
    const parts = [];
    for await (const chunk of req) parts.push(chunk);
    sent.push([req.url, JSON.parse(Buffer.concat(parts).toString())]);
    res.setHeader('Content-Type', 'application/json');
    res.end(JSON.stringify({ answer:'Ответ от сервера команды.', session_id:'service-session' }));
  }), t);
  const { server } = await createApp({ PROJECT_API_URL: upstream + '/api', PROJECT_API_CONTRACT:'draft', REVIEW_ACCESS_KEY:'qa' });
  const { say, lead, send } = client(await serve(server,t));
  assert.equal((await send('/config')).data.mode, 'live');
  const remote = await say('Какие есть решения?');
  assert.deepEqual(remote.data, { answer:'Ответ от сервера команды.', session_id:'service-session' });
  assert.deepEqual(sent, [['/api/chat',{ client_token:'a', session_id:null, text:'Какие есть решения?' }]]);
  assert.equal((await lead('service-session', '+7 (000) 000-00-00')).res.status, 501);
  assert.equal((await send('/chat/history', { client_token: 'a' })).res.status, 501);
  assert.equal((await send('/chat/history/delete', { client_token: 'a', session_id: 'service-session' })).res.status, 501);
  const auth = await send('/review/login', { key:'qa' });
  assert.equal((await send('/review', undefined, { headers:{ cookie:auth.res.headers.get('set-cookie').split(';')[0] }})).res.status, 501);
  assert.equal(sent.length, 1);
});

test('Extended proxy preserves chat actions and actionable errors', async t => {
  const upstream = await serve(createServer(async (req, res) => {
    const parts = [];
    for await (const chunk of req) parts.push(chunk);
    const body = JSON.parse(Buffer.concat(parts).toString());
    res.setHeader('Content-Type', 'application/json');
    if (req.url === '/api/lead') {
      res.statusCode = 409;
      return res.end(JSON.stringify({ error: { code: 'lead_not_requested' } }));
    }
    if (body.text === 'Жду ответа') {
      res.statusCode = 504;
      return res.end(JSON.stringify({ error: { code: 'consultant_timeout' } }));
    }
    const action = body.text === 'Отмените заявку' ? { type: 'lead_cancelled' } : undefined;
    res.end(JSON.stringify({ answer: 'Можем продолжить.', session_id: 'service-session', action }));
  }), t);
  const { server } = await createApp({
    PROJECT_API_URL: upstream + '/api', PROJECT_API_CONTRACT: 'extended', REVIEW_ACCESS_KEY: 'qa'
  });
  const { say, lead } = client(await serve(server, t));
  assert.equal((await say('Отмените заявку', 'service-session')).data.action.type, 'lead_cancelled');
  const conflict = await lead('service-session', '+70001234567');
  assert.equal(conflict.res.status, 409);
  assert.equal(conflict.data.error.code, 'lead_not_requested');
  assert.equal((await say('Продолжим', 'service-session')).res.status, 200);
  const timeout = await say('Жду ответа', 'service-session');
  assert.equal(timeout.res.status, 504);
  assert.equal(timeout.data.error.code, 'consultant_timeout');
});
