import { icon } from './icons.js';
import { markdown, safeHref } from './markdown.js';
import { request, DEFAULT_MAX, chatError, sessionUnavailable } from './api.js';
import { normalizePhone } from './phone.js';
import { mountChatHistory } from './chat-history.js';
import { mountWelcomeMotion } from './welcome-motion.js';
import { mountFieldCaret } from './field-caret.js';
import { formatTypography, keepShortWords } from './typography.js';

const prompts = [
  ['bolt', 'Почему выросли расходы на электроэнергию?'],
  ['home', 'Как организовать учёт электроэнергии в СНТ?'],
  ['chart', 'Как найти потери электроэнергии на предприятии?']
];
const formatTime = new Intl.DateTimeFormat('ru', { hour: '2-digit', minute: '2-digit' });
const number = new Intl.NumberFormat('ru', { maximumFractionDigits: 2 });
const newId = () => typeof crypto.randomUUID === 'function'
  ? crypto.randomUUID()
  : Array.from(crypto.getRandomValues(new Uint8Array(16)), value => value.toString(16).padStart(2, '0')).join('');
const rawTime = ms => Number.isFinite(ms) && ms >= 0 ? (ms >= 1000 ? number.format(ms / 1000) + ' с' : number.format(ms) + ' мс') : null;
const focusWithoutScroll = el => el?.focus({ preventScroll: true });
const desktopEnter = matchMedia('(min-width: 641px) and (pointer: fine)');
const fullScreen = matchMedia('(max-width: 640px), (max-width: 960px) and (max-height: 500px)');

function element(tag, className, text) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text !== undefined) el.textContent = keepShortWords(text);
  return el;
}
function clientToken() {
  const key = 'energytool.client.v1';
  let tabToken;
  try {
    tabToken = sessionStorage.getItem(key);
  } catch {}
  let token = tabToken || newId();
  try {
    const saved = localStorage.getItem(key);
    if (!saved) localStorage.setItem(key, token);
    else if (!tabToken) token = saved;
  } catch {}
  try {
    sessionStorage.setItem(key, token);
  } catch {}
  return token;
}
function avatar(size = 20) { return '<span class="assistant-glyph" aria-hidden="true">' + icon('sparkles', size) + '</span>'; }
function control(name, label, extra = '') {
  return '<button type="button" class="icon-button chat-control" data-control="' + name + '" aria-label="' + label + '" title="' + label + '" ' + extra + '>' + icon(name, 19) + '</button>';
}

export function mountAssistant(dialog, launcher) {
  dialog.innerHTML = `
    <div class="chat-layout">
      <header class="chat-header">
        ${avatar(23)}
        <div class="chat-brand"><h2 id="assistant-title" tabindex="-1">МТС EnergyTool</h2><p>AI-консультант</p></div>
        <div class="chat-controls">
          <button class="chat-history-toggle" type="button" data-control="chats" aria-label="Чаты" aria-controls="chat-history" aria-expanded="false">
            ${icon('message', 19)}<span aria-hidden="true">Чаты</span>
          </button>
          ${control('debug', 'Режим отладки', 'aria-pressed="false"')}
          ${control('reset', 'Новый диалог')}
          <span class="chat-header-divider"></span>
          ${control('close', 'Закрыть')}
        </div>
      </header>
      <div class="debug-banner" hidden>${icon('debug', 15)} Режим отладки включён</div>
      <div class="chat-viewport" tabindex="0" aria-label="Переписка">
        <section class="welcome"></section>
        <ol class="chat-messages" aria-label="Сообщения"></ol>
      </div>
      <div class="jump-anchor"><button type="button" class="jump-latest" hidden>${icon('down', 15)} К последнему сообщению</button></div>
      <footer class="chat-footer">
        <form class="composer">
          <label class="sr-only" for="chat-message">Сообщение</label>
          <div class="composer-field">
            <textarea id="chat-message" rows="1" placeholder="Опишите вашу задачу…" maxlength="${DEFAULT_MAX}" aria-describedby="chat-limit"></textarea>
            <button class="send-button" type="submit" aria-label="Отправить" title="Отправить" disabled>${icon('arrow', 21)}</button>
          </div>
          <div class="composer-meta">
            <span class="chat-mode" hidden>AI может ошибаться</span>
            <span id="chat-limit" hidden></span>
          </div>
        </form>
      </footer>
      <section id="chat-history" class="chat-history" aria-labelledby="history-title" hidden></section>
      <p class="sr-only" role="status" aria-live="polite" aria-atomic="true" data-live></p>
    </div>`;

  const get = selector => dialog.querySelector(selector);
  const title = get('#assistant-title');
  const debugToggle = get('[data-control="debug"]');
  const debugBanner = get('.debug-banner');
  const historyToggle = get('[data-control="chats"]');
  const historyPanel = get('#chat-history');
  const viewport = get('.chat-viewport');
  const welcome = get('.welcome');
  const messages = get('.chat-messages');
  const jump = get('.jump-latest');
  const composer = get('.composer');
  const input = get('textarea');
  const limit = get('#chat-limit');
  const send = get('.send-button');
  const live = get('[data-live]');
  const modeLabel = get('.chat-mode');
  const footer = get('.chat-footer');
  const reset = get('[data-control="reset"]');

  let mode = 'checking';
  let debug = false;
  let epoch = 0;
  let session = null;
  let firstTurnId = null;
  let pending = null;
  let failed = null;
  let offer = null;
  let leadForm = null;
  let leadSaved = false;
  let focusBack = false;
  let replies = [];
  let hasUpdates = false;
  let liveCount = 0;
  let screenRaf = 0;
  const token = clientToken();
  const refreshFieldCaret = mountFieldCaret(dialog);
  const history = mountChatHistory(historyPanel, {
    token,
    mobile: fullScreen,
    onOpen: restoreChat,
    onNew: startNew,
    onClose: () => closeHistory(true),
    onDelete: id => { if (id === session) clean(true); }
  });

  welcome.innerHTML = `
    <div class="welcome-card">
      <div class="welcome-eyebrow">Помощник EnergyTool</div>
      <h3>Помогу подобрать решение</h3>
      <p>Расскажите, какую задачу хотите решить. Помогу разобраться и при необходимости оформить заявку на консультацию</p>
      <div class="welcome-art" aria-hidden="true">
        <canvas class="welcome-particles"></canvas>
      </div>
    </div>
    <p class="suggestions-label" id="suggestions-label">С чего начнём?</p>
    <div class="suggestions" aria-labelledby="suggestions-label">${prompts.map(([glyph, prompt]) =>
      '<button type="button" class="prompt"><span class="prompt-icon">' + icon(glyph, 18) + '</span><span>' + prompt + '</span>' + icon('chevron', 16) + '</button>').join('')}</div>`;
  const pauseWelcomeMotion = mountWelcomeMotion(welcome.querySelector('canvas'));
  welcome.querySelectorAll('.prompt').forEach((button, i) => button.addEventListener('click', () => {
    input.value = prompts[i][1];
    updateComposer();
    focusWithoutScroll(input);
    input.setSelectionRange(input.value.length, input.value.length);
  }));

  request('/config').then(data => {
    mode = data.mode === 'live' ? 'live' : 'demo';
    modeLabel.hidden = mode !== 'live';
    input.maxLength = Number.isSafeInteger(data.max_message_chars) ? data.max_message_chars : DEFAULT_MAX;
    updateComposer();
  }).catch(() => { mode = 'unknown'; });

  function announce(text) {
    live.textContent = '';
    const counter = ++liveCount;
    requestAnimationFrame(() => { if (counter === liveCount && dialog.open) live.textContent = text; });
  }
  function updateComposer() {
    input.style.height = '0px';
    input.style.height = Math.min(input.scrollHeight, 112) + 'px';
    send.disabled = !input.value.trim() || input.value.length > input.maxLength || Boolean(pending || failed || leadForm?.operation || leadForm?.needsRetry || leadForm?.sessionUnavailable);
    const remaining = input.maxLength - input.value.length;
    limit.textContent = remaining <= 200 ? (remaining <= 0 ? 'Лимит: ' + input.maxLength + ' знаков' : remaining + ' / ' + input.maxLength) : '';
    limit.hidden = remaining > 200;
    refreshFieldCaret();
  }
  function mobileBox() {
    if (!dialog.open || !fullScreen.matches || !window.visualViewport) {
      dialog.style.removeProperty('--vv-top');
      dialog.style.removeProperty('--vv-height');
      return;
    }
    const vv = window.visualViewport;
    const keepAtEnd = messages.childElementCount && atEnd();
    dialog.style.setProperty('--vv-top', Math.round(vv.offsetTop) + 'px');
    dialog.style.setProperty('--vv-height', Math.round(vv.height) + 'px');
    if (leadForm?.element.contains(document.activeElement)) {
      const r = document.activeElement.getBoundingClientRect();
      const box = viewport.getBoundingClientRect();
      if (r.bottom + 16 > box.bottom) viewport.scrollTop += r.bottom + 16 - box.bottom;
      else if (r.top - 16 < box.top) viewport.scrollTop += r.top - 16 - box.top;
    } else if (keepAtEnd) {
      scrollLatest();
    }
  }
  function scheduleMobileBox() { cancelAnimationFrame(screenRaf); screenRaf = requestAnimationFrame(mobileBox); }
  window.visualViewport?.addEventListener('resize', scheduleMobileBox);
  window.visualViewport?.addEventListener('scroll', scheduleMobileBox);
  fullScreen.addEventListener('change', scheduleMobileBox);

  const atEnd = () => viewport.scrollHeight - viewport.clientHeight - viewport.scrollTop < 75;
  function scrollLatest() {
    viewport.scrollTop = viewport.scrollHeight;
    hasUpdates = false;
    jump.hidden = true;
  }
  function endedOrKeep(callback, force = false) {
    const wasNear = atEnd();
    const previous = viewport.scrollTop;
    callback();
    if (force || wasNear) scrollLatest();
    else {
      viewport.scrollTop = previous;
      hasUpdates = true;
      jump.hidden = false;
    }
  }
  viewport.addEventListener('scroll', () => {
    if (atEnd()) hasUpdates = false;
    jump.hidden = !hasUpdates;
  }, { passive: true });
  viewport.addEventListener('click', e => {
    const disclosure = e.target.closest('.debug-details summary');
    if (disclosure && !disclosure.parentElement.open && atEnd()) requestAnimationFrame(scrollLatest);
  });
  jump.addEventListener('click', () => {
    const last = messages.lastElementChild;
    if (last) { last.tabIndex = -1; focusWithoutScroll(last); }
    scrollLatest();
  });

  function clean(preserveDraft = false) {
    epoch++;
    if (pending) {
      pending.controller.abort();
      clearTimeout(pending.slow);
    }
    if (leadForm?.operation) leadForm.operation.controller.abort();
    pending = null;
    failed = null;
    session = null;
    history.setActive(null);
    firstTurnId = null;
    leadSaved = false;
    leadForm = null;
    offer = null;
    replies = [];
    ++liveCount;
    live.textContent = '';
    messages.replaceChildren();
    welcome.hidden = false;
    hasUpdates = false;
    jump.hidden = true;
    viewport.scrollTop = 0;
    if (!preserveDraft) input.value = '';
    updateComposer();
  }

  function showHistory() {
    const nearEnd = atEnd();
    const scrollTop = viewport.scrollTop;
    const hadUpdates = hasUpdates;
    historyPanel.hidden = false;
    pauseWelcomeMotion?.(true);
    historyToggle.setAttribute('aria-expanded', 'true');
    historyToggle.setAttribute('aria-label', 'Скрыть список чатов');
    viewport.inert = true;
    footer.inert = true;
    jump.inert = true;
    debugBanner.inert = true;
    debugToggle.hidden = true;
    reset.hidden = true;
    focusWithoutScroll(history.heading);
    viewport.scrollTop = nearEnd ? viewport.scrollHeight : scrollTop;
    hasUpdates = hadUpdates && !atEnd();
    jump.hidden = !hasUpdates;
    history.refresh(true);
  }

  function closeHistory(restoreFocus = false) {
    history.stop();
    historyPanel.hidden = true;
    pauseWelcomeMotion?.(false);
    historyToggle.setAttribute('aria-expanded', 'false');
    historyToggle.setAttribute('aria-label', 'Чаты');
    viewport.inert = false;
    footer.inert = false;
    jump.inert = false;
    debugBanner.inert = false;
    debugToggle.hidden = false;
    reset.hidden = false;
    if (restoreFocus) focusWithoutScroll(historyToggle);
  }

  function startNew() {
    const fromHistory = !historyPanel.hidden;
    closeHistory();
    clean(!fromHistory && Boolean(failed?.sessionUnavailable || leadForm?.sessionUnavailable));
    focusWithoutScroll(fromHistory && fullScreen.matches ? title : input);
    announce('Начат новый диалог');
  }

  function restoreChat(saved) {
    closeHistory();
    if (!saved) {
      focusWithoutScroll(title);
      return;
    }

    clean();
    session = saved.id;
    history.setActive(session);
    welcome.hidden = true;
    const action = saved.action;
    let actionRow = null;
    for (const message of saved.messages) {
      if (!['user', 'assistant'].includes(message.role) || typeof message.text !== 'string') continue;
      const turn = turnRow(message.role, message.text, message.created_at);
      if (message.id) turn.row.dataset.messageId = message.id;
      if (message.id && message.id === action?.message_id) actionRow = turn;
      messages.append(turn.row);
      if (message.role === 'assistant') {
        const reply = { ...turn, id: message.id, debug: message.debug };
        replies.push(reply);
        refreshDebug(reply);
      }
    }
    if (action?.type === 'lead_created' && action.lead_id) {
      const replace = actionRow && actionRow.row.querySelector('.bubble')?.textContent === 'Заявка оформлена.';
      confirmLead(action.lead_id, actionRow?.row);
      if (replace) actionRow.row.hidden = true;
    } else if (action?.type === 'open_lead_form') {
      createLeadForm();
    } else if (action?.type === 'offer_lead') {
      const body = actionRow?.body ?? replies.at(-1)?.body;
      if (body) responseAction(action, body);
    }
    updateControls();
    scrollLatest();
    focusWithoutScroll(title);
    announce('Диалог открыт');
  }

  function open() {
    if (dialog.open) { focusWithoutScroll(fullScreen.matches ? title : input); return; }
    clean();
    debug = false;
    debugToggle.setAttribute('aria-pressed', 'false');
    debugBanner.hidden = true;
    dialog.showModal();
    focusBack = true;
    launcher.setAttribute('aria-expanded', 'true');
    focusWithoutScroll(title);
    mobileBox();
    updateComposer();
  }
  function dismiss() {
    if (!dialog.open) return;
    closeHistory();
    clean();
    dialog.close();
    launcher.setAttribute('aria-expanded', 'false');
    focusBack = false;
    focusWithoutScroll(launcher);
  }
  get('[data-control="close"]').addEventListener('click', dismiss);
  dialog.addEventListener('cancel', e => {
    e.preventDefault();
    if (historyPanel.hidden) dismiss();
    else if (!history.dismissActions()) closeHistory(true);
  });
  dialog.addEventListener('close', () => {
    if (!focusBack) return;
    focusBack = false;
    closeHistory();
    clean();
    launcher.setAttribute('aria-expanded', 'false');
    focusWithoutScroll(launcher);
  });
  reset.addEventListener('click', startNew);
  historyToggle.addEventListener('click', () => {
    if (historyPanel.hidden) showHistory();
    else closeHistory(true);
  });
  debugToggle.addEventListener('click', () => {
    debug = !debug;
    debugToggle.setAttribute('aria-pressed', String(debug));
    debugBanner.hidden = !debug;
    replies.forEach(reply => refreshDebug(reply));
    announce(debug ? 'Режим отладки включён' : 'Режим отладки выключен');
  });

  function turnRow(kind, text, timestamp) {
    const row = element('li', 'turn turn-' + kind);
    if (kind === 'assistant') row.insertAdjacentHTML('beforeend', avatar(17));
    const body = element('div', 'turn-body');
    body.append(element('p', 'turn-caption', kind === 'assistant' ? 'AI-консультант' : 'Вы'));
    if (text !== undefined) {
      const bubble = element('div', 'bubble');
      if (kind === 'assistant') bubble.append(markdown(text));
      else bubble.textContent = keepShortWords(text);
      body.append(bubble);
    }
    const date = timestamp === undefined ? new Date() : new Date(timestamp);
    if (timestamp !== null && Number.isFinite(date.getTime())) {
      const time = element('time', 'turn-time', formatTime.format(date));
      time.dateTime = date.toISOString();
      body.append(time);
    }
    row.append(body);
    return { row, body };
  }
  function debugGroup(name, rows) {
    if (!Array.isArray(rows) || !rows.length) return null;
    const group = element('div', 'debug-group');
    group.append(element('p', 'debug-group-title', name));
    const list = element('ul');
    for (const source of rows.slice(0, 16)) {
      if (!source || typeof source.title !== 'string') continue;
      const li = element('li');
      const href = safeHref(source.url);
      if (href) {
        const link = element('a', '', source.title);
        link.href = href;
        link.rel = 'noopener noreferrer';
        link.target = '_blank';
        li.append(link);
      } else li.append(element('span', '', source.title));
      if (source.section) li.append(element('span', 'source-detail', source.section));
      if (source.excerpt) li.append(element('blockquote', 'source-detail', source.excerpt));
      if (Number.isFinite(source.score) && source.score >= 0 && source.score <= 1) li.append(element('span', 'source-detail', 'Релевантность: ' + number.format(source.score) + ' / 1'));
      list.append(li);
    }
    if (!list.children.length) return null;
    group.append(list);
    return group;
  }
  function refreshDebug(reply) {
    if (!debug) {
      reply.details?.remove();
      reply.details = null;
      return;
    }
    if (reply.details) return;
    const details = element('details', 'debug-details');
    details.dataset.messageId = reply.id;
    const summary = element('summary');
    summary.innerHTML = icon('debug', 16) + '<span>Как подготовлен ответ</span>' + icon('more', 15);
    const contents = element('div', 'debug-content');
    const d = reply.debug;
    const metrics = [];
    if (rawTime(d?.processing_ms)) metrics.push('Обработка на сервере: ' + rawTime(d.processing_ms));
    if (rawTime(reply.wait)) metrics.push('Ожидание в браузере: ' + rawTime(reply.wait));
    metrics.forEach(text => contents.append(element('p', '', text)));
    if (d?.search === 'not_used') contents.append(element('p', '', 'Поиск по базе для этого ответа не выполнялся.'));
    else {
      if (d?.search === 'simulated') contents.append(element('p', '', 'Пример отладки: ответ по демонстрационному сценарию.'));
      const sources = debugGroup(d?.search === 'simulated' ? 'Материал сценария' : 'Использованные документы', d?.sources);
      const candidates = debugGroup('Кандидаты поиска', d?.candidates);
      if (sources) contents.append(sources);
      if (candidates) contents.append(candidates);
      if (!sources && !candidates) contents.append(element('p', '', 'Данные отладки недоступны.'));
    }
    details.append(summary, contents);
    reply.body.append(details);
    reply.details = details;
  }

  function removeOffer() {
    offer?.remove();
    offer = null;
  }
  function responseAction(action, body) {
    if (action?.type === 'lead_created' && typeof action.lead_id === 'string' && action.lead_id) {
      confirmLead(action.lead_id);
    } else if (action?.type === 'lead_cancelled') {
      removeOffer();
      leadForm?.element.remove();
      leadForm = null;
    } else if (action?.type === 'offer_lead' && !leadForm && !leadSaved) {
      removeOffer();
      offer = element('button', 'offer-button', 'Оставить заявку');
      offer.type = 'button';
      offer.insertAdjacentHTML('afterbegin', icon('phone', 16));
      offer.addEventListener('click', () => {
        if (pending || failed || leadForm || leadSaved) return;
        submit('Хочу оставить заявку', false, true);
      });
      body.append(offer);
    } else if (action?.type === 'open_lead_form' && !leadSaved) {
      removeOffer();
      if (!leadForm) createLeadForm();
    }
  }

  function updateControls() {
    if (offer) offer.disabled = Boolean(pending || failed || leadForm);
    if (leadForm) {
      const locked = Boolean(pending || failed || leadForm.operation || leadForm.sessionUnavailable);
      leadForm.fields.forEach(field => { field.disabled = locked; });
      leadForm.submit.disabled = locked;
      leadForm.skip.disabled = locked;
    }
    updateComposer();
  }
  function submit(text, useDraft = true, fromOffer = false) {
    const value = text.trim();
    if (!value || value.length > input.maxLength || pending || failed || leadForm?.operation || leadForm?.needsRetry || leadForm?.sessionUnavailable) return;
    if (useDraft) input.value = '';
    if (useDraft && !fullScreen.matches && document.activeElement === send) focusWithoutScroll(input);
    if (fromOffer) {
      removeOffer();
      focusWithoutScroll(fullScreen.matches ? title : input);
    }
    const row = turnRow('user', value);
    const turn = { id: newId(), text: value, sessionId: session, row: row.row, fromOffer };
    if (!session && !firstTurnId) firstTurnId = newId();
    welcome.hidden = true;
    messages.append(row.row);
    runTurn(turn, true);
  }
  function statusRow(turn) {
    const row = element('li', 'turn turn-status');
    const state = element('div', 'response-state');
    state.innerHTML = '<span class="loading-dots" aria-hidden="true"><i></i><i></i><i></i></span><span>Готовлю ответ…</span>';
    row.append(state);
    turn.row.after(row);
    return { row, state };
  }
  async function runTurn(turn, firstTry) {
    turn.errorNode?.remove();
    failed = null;
    const attempt = { controller: new AbortController(), epoch, slow: 0 };
    pending = attempt;
    let status;
    endedOrKeep(() => { status = statusRow(turn); }, firstTry);
    updateControls();
    announce('Готовлю ответ');
    attempt.slow = setTimeout(() => {
      status.state.lastElementChild.textContent = keepShortWords('Ответ занимает больше времени, чем обычно');
      announce(status.state.lastElementChild.textContent);
    }, 10000);
    const start = performance.now();
    const isCurrent = () => dialog.open && epoch === attempt.epoch && pending === attempt;
    try {
      const data = await request('/chat', { body: {
        client_token: token, session_id: turn.sessionId, text: turn.text, request_id: turn.id, ...(firstTurnId ? { conversation_id: firstTurnId } : {})
      }, signal: attempt.controller.signal });
      if (!isCurrent()) return;
      if (typeof data.session_id !== 'string' || !data.session_id || typeof data.answer !== 'string' || !data.answer.trim()) throw new Error('bad response');
      session = data.session_id;
      history.setActive(session);
      history.refresh();
      const result = turnRow('assistant', data.answer, data.created_at);
      const reply = { ...result, id: data.message_id || turn.id, debug: data.debug, wait: performance.now() - start };
      reply.row.dataset.messageId = reply.id;
      replies.push(reply);
      const isOfferResult = turn.fromOffer && data.action?.type === 'open_lead_form';
      endedOrKeep(() => {
        status.row.replaceWith(result.row);
        responseAction(data.action, result.body);
        refreshDebug(reply);
      });
      if (isOfferResult && leadForm && !input.value && historyPanel.hidden) focusWithoutScroll(leadForm.heading);
      if (historyPanel.hidden) announce('AI-консультант: ' + data.answer + (isOfferResult ? ' В чате открылась форма заявки.' : ''));
    } catch (error) {
      if (!isCurrent()) return;
      turn.sessionUnavailable = sessionUnavailable(error);
      failed = turn;
      const errorRow = element('li', 'turn turn-status');
      const block = element('div', 'chat-error');
      const info = element('p', '', chatError(error));
      info.insertAdjacentHTML('afterbegin', icon('error', 18));
      const tooLong = error?.code === 'text_too_long';
      const conflict = error?.code === 'request_id_conflict';
      const recover = element('button', 'text-button', turn.sessionUnavailable
        ? 'Начать новый диалог' : tooLong ? 'Сократить сообщение' : conflict ? 'Исправить отправку' : 'Повторить');
      recover.type = 'button';
      recover.addEventListener('click', () => {
        if (pending) return;
        if (turn.sessionUnavailable) {
          const old = turn.text;
          clean(true);
          if (!input.value) input.value = old;
          updateComposer();
          focusWithoutScroll(input);
          announce('Начат новый диалог');
        } else if (tooLong || conflict) {
          if (!input.value) input.value = turn.text;
          turn.row.remove();
          errorRow.remove();
          failed = null;
          updateControls();
          focusWithoutScroll(input);
        } else {
          focusWithoutScroll(input);
          runTurn(turn, false);
        }
      });
      block.append(info, recover);
      errorRow.append(block);
      turn.errorNode = errorRow;
      endedOrKeep(() => status.row.replaceWith(errorRow));
      announce(info.textContent);
    } finally {
      clearTimeout(attempt.slow);
      if (isCurrent()) {
        pending = null;
        updateControls();
      }
    }
  }

  function createLeadForm() {
    const row = element('li', 'lead-row');
    row.innerHTML = `
      <form class="lead-card" aria-labelledby="lead-title" novalidate autocomplete="off">
        <div class="lead-heading"><span>${icon('phone', 20)}</span><div>
          <h3 id="lead-title" tabindex="-1">Заявка на консультацию</h3>
          <p>${mode === 'demo' ? 'Для демонстрации укажите тестовый номер.' : 'Оставьте телефон, чтобы специалист мог связаться с вами.'}</p>
        </div></div>
        <label for="lead-phone">Телефон <span class="required">*</span></label>
        <input type="tel" id="lead-phone" name="phone" required maxlength="32" placeholder="+7 (___) ___-__-__" aria-describedby="phone-error">
        <p class="field-error" id="phone-error" hidden></p>
        <label for="lead-name">ФИО <span>необязательно</span></label>
        <input id="lead-name" name="name" maxlength="120" placeholder="Как к вам обращаться">
        <label for="lead-company">Компания <span>необязательно</span></label>
        <input id="lead-company" name="company" maxlength="120" placeholder="Название организации">
        <p class="form-error" hidden></p>
        <div class="lead-actions"><button class="lead-submit" type="submit">Оформить заявку</button>
        <button class="text-button lead-skip" type="button">Продолжить без заявки</button></div>
      </form>`;
    formatTypography(row);
    const lead = {
      element: row,
      form: row.querySelector('form'),
      heading: row.querySelector('h3'),
      fields: [...row.querySelectorAll('input')],
      phone: row.querySelector('input[type="tel"]'),
      phoneError: row.querySelector('#phone-error'),
      error: row.querySelector('.form-error'),
      submit: row.querySelector('.lead-submit'),
      skip: row.querySelector('.lead-skip'),
      key: null, signature: null, operation: null, needsRetry: false
    };
    leadForm = lead;
    messages.append(row);
    lead.phone.addEventListener('input', () => {
      lead.phone.removeAttribute('aria-invalid');
      lead.phoneError.hidden = true;
    });
    lead.form.addEventListener('submit', e => { e.preventDefault(); sendLead(lead, false); });
    lead.skip.addEventListener('click', () => sendLead(lead, true));
  }

  function invalidPhone(lead) {
    lead.phoneError.textContent = keepShortWords('Укажите телефон из 10–15 цифр.');
    lead.phoneError.hidden = false;
    lead.phone.setAttribute('aria-invalid', 'true');
    focusWithoutScroll(lead.phone);
    announce(lead.phoneError.textContent);
  }
  async function sendLead(lead, cancel) {
    if (!session || pending || lead.operation || lead.sessionUnavailable) return;
    const [phoneInput, nameInput, companyInput] = lead.fields;
    const phone = normalizePhone(phoneInput.value);
    if (!cancel && !phone) { invalidPhone(lead); return; }
    const contact = { phone, name: nameInput.value.trim(), company: companyInput.value.trim() };
    const signature = JSON.stringify(contact);
    if (!cancel && signature !== lead.signature) {
      lead.signature = signature;
      lead.key = newId();
    }
    lead.cancelKey ??= newId();
    const op = { controller: new AbortController(), epoch };
    lead.operation = op;
    lead.error.hidden = true;
    lead.submit.textContent = cancel ? 'Закрываем форму…' : 'Сохраняем заявку…';
    announce(lead.submit.textContent);
    updateControls();
    const isCurrent = () => dialog.open && epoch === op.epoch && leadForm === lead;
    let focusPhone = false;
    try {
      const data = await request(cancel ? '/lead/cancel' : '/lead', { body: {
        client_token: token, session_id: session, request_id: cancel ? lead.cancelKey : lead.key, ...(cancel ? {} : contact)
      }, signal: op.controller.signal });
      if (!isCurrent()) return;
      if (data.status === 'created' && typeof data.lead_id === 'string' && data.lead_id) {
        endedOrKeep(() => confirmLead(data.lead_id), true);
        history.refresh();
        if (historyPanel.hidden) {
          focusWithoutScroll(messages.lastElementChild?.querySelector('h3'));
          announce('Заявка оформлена.');
        }
      } else if (cancel && data.status === 'cancelled') {
        lead.element.remove();
        leadForm = null;
        const cancelRow = turnRow('assistant', 'Продолжаем без заявки. Можете задать следующий вопрос.');
        endedOrKeep(() => messages.append(cancelRow.row), true);
        history.refresh();
        if (historyPanel.hidden) {
          focusWithoutScroll(input);
          announce('Продолжаем без заявки');
        }
      } else throw new Error('bad response');
    } catch (error) {
      if (!isCurrent()) return;
      if (error?.code === 'lead_not_requested') {
        responseAction({ type: 'lead_cancelled' });
        history.refresh();
        if (historyPanel.hidden) {
          focusWithoutScroll(input);
          announce('Форма заявки уже закрыта. Можете продолжить диалог.');
        }
      } else if (error?.code === 'phone_invalid') {
        lead.needsRetry = false;
        focusPhone = true;
      } else {
        lead.needsRetry = !cancel;
        lead.sessionUnavailable = sessionUnavailable(error);
        lead.error.textContent = keepShortWords(lead.sessionUnavailable
          ? 'Этот диалог больше недоступен. Начните новый диалог.'
          : cancel ? 'Не удалось закрыть форму. Повторите действие.' : 'Не удалось подтвердить заявку. Данные сохранены в форме, можно повторить отправку.');
        lead.error.hidden = false;
        announce(lead.error.textContent);
      }
    } finally {
      lead.operation = null;
      if (isCurrent()) {
        lead.submit.textContent = lead.needsRetry ? 'Повторить отправку' : 'Оформить заявку';
      }
      if (dialog.open && epoch === op.epoch) updateControls();
      if (isCurrent() && focusPhone) invalidPhone(lead);
    }
  }
  function confirmLead(id, after) {
    if (leadSaved) return;
    leadSaved = true;
    const existingRow = leadForm?.element;
    removeOffer();
    leadForm = null;
    const row = element('li', 'lead-row');
    row.innerHTML = '<div class="lead-success"><span class="success-icon">' + icon('check', 20) + '</span><div><h3 tabindex="-1">Заявка оформлена</h3><p></p></div></div>';
    row.dataset.leadId = id;
    row.querySelector('p').textContent = keepShortWords(mode === 'demo'
      ? 'Тестовая заявка сохранена. Вы можете продолжить разговор.'
      : 'Заявка сохранена. Можете продолжить разговор, пока ждёте связи со специалистом.');
    if (existingRow) existingRow.remove();
    if (after) after.after(row);
    else messages.append(row);
  }

  input.addEventListener('input', updateComposer);
  input.addEventListener('keydown', e => {
    if (!desktopEnter.matches || e.key !== 'Enter' || e.shiftKey || e.isComposing || e.keyCode === 229) return;
    e.preventDefault();
    if (!send.disabled) composer.requestSubmit();
  });
  composer.addEventListener('submit', e => { e.preventDefault(); submit(input.value); });
  return { open };
}
