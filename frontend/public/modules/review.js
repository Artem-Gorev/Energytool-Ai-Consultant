import { request } from './api.js';
import { markdown } from './markdown.js';
import { formatTypography, keepShortWords } from './typography.js';
import { mountFieldCaret } from './field-caret.js';

const q = selector => document.querySelector(selector);
const access = q('#review-access');
const error = q('#access-error');
const board = q('#review-board');
const state = q('#review-state');
const list = q('#review-list');
const details = q('#review-details');
const tabs = [...document.querySelectorAll('[role="tab"]')];
const formatter = new Intl.DateTimeFormat('ru', { dateStyle: 'short', timeStyle: 'short' });
const format = value => {
  const date = new Date(value);
  return !value || !Number.isFinite(date.getTime()) ? 'Дата не указана' : formatter.format(date);
};
let view = 'dialogs';
let selected = null;
let data = { sessions: [], leads: [] };
let loadCount = 0;
const node = (tag, text, cls) => {
  const el = document.createElement(tag);
  if (cls) el.className = cls;
  if (text !== undefined) el.textContent = keepShortWords(text);
  return el;
};

function showView(next, id = null) { view = next; selected = id; paint(); }
function paint() {
  const leadView = view === 'leads';
  tabs.forEach((tab, i) => {
    const active = i === Number(leadView);
    tab.setAttribute('aria-selected', String(active));
    tab.tabIndex = active ? 0 : -1;
    tab.querySelector('span').textContent = (i === 0 ? data.sessions : data.leads).length;
  });
  q('#review-panel').setAttribute('aria-labelledby', tabs[Number(leadView)].id);
  const items = [...(leadView ? data.leads : data.sessions)].sort((a,b) => String(b.created_at).localeCompare(String(a.created_at)));
  const item = items.find(x => x.id === selected) || items[0];
  selected = item?.id ?? null;
  list.replaceChildren();
  details.replaceChildren();
  if (!item) {
    list.append(node('p', leadView ? 'Заявок пока нет.' : 'Диалогов пока нет.', 'review-empty'));
    details.append(node('h2', 'Здесь появится история'), node('p', 'После консультации нажмите «Обновить».'));
    return;
  }
  for (const row of items) {
    const caption = (leadView ? row.summary?.need : row.messages?.find(m => m.role === 'user')?.text) || (leadView ? 'Заявка' : 'Диалог');
    const button = node('button', '', 'review-row');
    button.type = 'button';
    button.setAttribute('aria-current', String(row.id === selected));
    button.dataset.itemId = row.id;
    button.append(node('strong', caption.length > 78 ? caption.slice(0,75) + '…' : caption));
    button.append(node('small', format(row.created_at) + (row.lead_id ? ' · Есть заявка' : '')));
    button.addEventListener('click', () => {
      selected = row.id;
      paint();
      [...list.children].find(el => el.dataset.itemId === row.id)?.focus({ preventScroll: true });
    });
    list.append(button);
  }
  if (leadView) showLead(item);
  else showDialogue(item);
}
function jumpButton(text, nextView, id) {
  const b = node('button', text, 'review-inline');
  b.type = 'button';
  b.addEventListener('click', () => {
    showView(nextView, id);
    details.querySelector('h2')?.focus({ preventScroll: false });
  });
  return b;
}
function showDialogue(item) {
  const h = node('h2', 'Диалог');
  h.tabIndex = -1;
  details.append(h, node('p', format(item.created_at) + (item.lead_id ? ' · Есть заявка' : ' · Без заявки')));
  if (item.lead_id && data.leads.some(l => l.id === item.lead_id)) details.append(jumpButton('Открыть заявку ↗', 'leads', item.lead_id));
  const transcript = node('ol', undefined, 'review-transcript');
  for (const m of item.messages ?? []) {
    const user = m.role === 'user';
    const li = node('li', undefined, user ? 'review-user' : '');
    li.append(node('strong', (user ? 'Клиент' : 'AI-консультант') + ' · ' + format(m.created_at)));
    if (user) li.append(keepShortWords(String(m.text ?? '')));
    else li.append(markdown(m.text ?? ''));
    transcript.append(li);
  }
  details.append(transcript);
}
function showLead(item) {
  const h = node('h2', 'Заявка на консультацию');
  h.tabIndex = -1;
  details.append(h, node('p', format(item.created_at)));
  const summary = node('dl');
  const pairs = [
    ['Итоговая потребность', item.summary?.need], ['Вводные клиента', item.summary?.context],
    ['Предложенное решение', item.summary?.recommendation], ['Открытые вопросы', item.summary?.open_questions],
    ['Телефон', item.contact?.phone], ['ФИО', item.contact?.name], ['Компания', item.contact?.company]
  ];
  for (const [key,value] of pairs) summary.append(node('dt', key), node('dd', value || '—'));
  details.append(summary);
  if (data.sessions.some(s => s.id === item.session_id)) details.append(jumpButton('Открыть исходный диалог ↗', 'dialogs', item.session_id));
}
function showState(text, retry = false) {
  state.hidden = false;
  state.replaceChildren(keepShortWords(text));
  if (retry) {
    const b = node('button', 'Повторить', 'review-inline');
    b.type = 'button';
    b.addEventListener('click', load);
    state.append(b);
  }
}
async function load() {
  const count = ++loadCount;
  showState('Загружаем данные…');
  try {
    const records = await request('/review');
    if (count !== loadCount) return;
    if (!Array.isArray(records.sessions) || !Array.isArray(records.leads)) throw new Error('bad review data');
    data = records;
    access.hidden = true;
    board.hidden = false;
    state.hidden = true;
    paint();
  } catch (e) {
    if (count !== loadCount) return;
    if (e.status === 401) {
      data = { sessions: [], leads: [] };
      list.replaceChildren();
      details.replaceChildren();
      board.hidden = true;
      access.hidden = false;
      state.hidden = true;
    } else if (e.status === 501) showState('В черновом API команды ещё нет истории для жюри.');
    else showState('Не удалось загрузить историю.', true);
  }
}
access.addEventListener('submit', async e => {
  e.preventDefault();
  error.hidden = true;
  const button = access.querySelector('button');
  if (button.disabled) return;
  button.disabled = true;
  try {
    await request('/review/login', { body: { key: q('#review-key').value } });
    access.reset();
    access.hidden = true;
    await load();
  } catch (e) {
    error.textContent = keepShortWords(e.status === 401 ? 'Код не подошёл.' : e.status === 429 ? 'Попробуйте снова через минуту.' : 'Не удалось войти. Попробуйте ещё раз.');
    error.hidden = false;
  } finally { button.disabled = false; }
});
tabs.forEach((tab, i) => {
  tab.addEventListener('click', () => showView(i ? 'leads' : 'dialogs'));
  tab.addEventListener('keydown', e => {
    if (!['ArrowRight','ArrowLeft','Home','End'].includes(e.key)) return;
    e.preventDefault();
    const next = e.key === 'Home' ? 0 : e.key === 'End' ? 1 : 1 - i;
    showView(next ? 'leads' : 'dialogs');
    tabs[next].focus();
  });
});
q('#review-refresh').addEventListener('click', load);
q('#review-logout').addEventListener('click', async () => {
  try { await request('/review/logout', { body: {} }); await load(); }
  catch { showState('Не удалось завершить сеанс проверки.', true); }
});
formatTypography(document.body);
mountFieldCaret(access);
load();
