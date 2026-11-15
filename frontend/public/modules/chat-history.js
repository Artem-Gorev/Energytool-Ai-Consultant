import { request, sessionUnavailable } from './api.js';
import { icon } from './icons.js';
import { keepShortWords } from './typography.js';

const dateFormat = new Intl.DateTimeFormat('ru', {
  day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'
});

export function mountChatHistory(panel, { token, mobile, onOpen, onNew, onClose, onDelete }) {
  panel.innerHTML = `
    <header class="history-header">
      <button class="icon-button history-back" type="button" aria-label="Вернуться к переписке">
        ${icon('left', 19)}
      </button>
      <h3 id="history-title" tabindex="-1">Чаты</h3>
      <button class="icon-button history-select" type="button" aria-label="Выбрать чаты" aria-expanded="false" aria-controls="history-selection" hidden>
        ${icon('options', 20)}
      </button>
    </header>
    <div class="history-selection" id="history-selection" hidden>
      <span class="history-selection-count" aria-live="polite"></span>
      <button class="history-delete-selected" type="button" disabled>${icon('trash', 17)} В корзину</button>
    </div>
    <div class="history-body">
      <button class="history-new" type="button">${icon('plus', 18)} Новый диалог</button>
      <p class="history-notice" role="status" hidden></p>
      <button class="text-button history-retry" type="button" hidden>Повторить</button>
      <p class="history-open-status" role="status" hidden></p>
      <ul class="history-list" aria-label="Сохранённые чаты"></ul>
    </div>`;

  const heading = panel.querySelector('h3');
  const newChat = panel.querySelector('.history-new');
  const select = panel.querySelector('.history-select');
  const selectionBar = panel.querySelector('.history-selection');
  const count = panel.querySelector('.history-selection-count');
  const deleteSelected = panel.querySelector('.history-delete-selected');
  const list = panel.querySelector('.history-list');
  const notice = panel.querySelector('.history-notice');
  const retry = panel.querySelector('.history-retry');
  const openStatus = panel.querySelector('.history-open-status');
  let listing = null;
  let opening = null;
  let activeId = null;
  let revealed = null;
  let selecting = false;
  const selected = new Set();
  const deleting = new Set();

  newChat.addEventListener('click', onNew);
  panel.querySelector('.history-back').addEventListener('click', onClose);
  retry.addEventListener('click', () => refresh(true));
  select.addEventListener('click', () => setSelecting(!selecting));
  deleteSelected.addEventListener('click', () => deleteSessions([...selected]));
  mobile.addEventListener('change', () => {
    reveal();
    setSelecting(false);
  });

  function setActive(id) {
    activeId = id;
    for (const button of list.querySelectorAll('.history-item')) {
      if (button.dataset.chatId === id) button.setAttribute('aria-current', 'true');
      else button.removeAttribute('aria-current');
    }
  }

  function reveal(row = null) {
    if (revealed === row) return;
    if (revealed) {
      revealed.removeAttribute('data-revealed');
      revealed.querySelector('.history-delete').inert = true;
    }
    revealed = row;
    if (row) {
      row.setAttribute('data-revealed', '');
      row.querySelector('.history-delete').inert = false;
    }
  }

  function updateSelection() {
    const buttons = list.querySelectorAll('.history-item');
    select.hidden = mobile.matches || !buttons.length;
    select.setAttribute('aria-expanded', String(selecting));
    select.setAttribute('aria-label', selecting ? 'Отменить выбор чатов' : 'Выбрать чаты');
    selectionBar.hidden = !selecting;
    newChat.hidden = selecting;
    count.textContent = 'Выбрано: ' + selected.size;
    deleteSelected.disabled = !selected.size || Boolean(deleting.size);
    for (const button of buttons) {
      if (selecting) button.setAttribute('aria-pressed', String(selected.has(button.dataset.chatId)));
      else button.removeAttribute('aria-pressed');
    }
  }

  function setSelecting(enabled) {
    selecting = enabled && !mobile.matches;
    if (!selecting) selected.clear();
    updateSelection();
  }

  function activate(id) {
    if (!selecting) return openSession(id);
    if (deleting.size) return;
    if (selected.has(id)) selected.delete(id);
    else selected.add(id);
    updateSelection();
  }

  function addSwipe(row, surface, id, trash) {
    let gesture = null;
    let ignoreClickUntil = 0;

    surface.addEventListener('pointerdown', event => {
      if (!mobile.matches || !event.isPrimary || event.button !== 0 || deleting.has(id)) return;
      ignoreClickUntil = 0;
      gesture = { id: event.pointerId, x: event.clientX, y: event.clientY, offset: 0, dragging: false };
    });
    row.addEventListener('pointermove', event => {
      if (!mobile.matches || event.pointerId !== gesture?.id) return;
      const dx = event.clientX - gesture.x;
      if (!gesture.dragging) {
        const dy = event.clientY - gesture.y;
        if (Math.max(Math.abs(dx), Math.abs(dy)) < 8) return;
        if (Math.abs(dy) >= Math.abs(dx) || (dx > 0 && revealed !== row)) {
          gesture = null;
          return;
        }
        gesture.dragging = true;
        gesture.width = trash.offsetWidth;
        gesture.start = revealed === row ? -gesture.width : 0;
        if (revealed !== row) reveal();
        row.setPointerCapture(event.pointerId);
        row.classList.add('is-dragging');
      }
      gesture.offset = Math.min(0, Math.max(-gesture.width, gesture.start + dx));
      row.style.setProperty('--history-shift', gesture.offset + 'px');
    });

    function finish(event) {
      if (event.pointerId !== gesture?.id) return;
      if (gesture.dragging) {
        if (mobile.matches && event.type === 'pointerup') {
          ignoreClickUntil = performance.now() + 350;
          reveal(-gesture.offset >= gesture.width / 2 ? row : null);
        }
        row.classList.remove('is-dragging');
        row.style.removeProperty('--history-shift');
      }
      gesture = null;
    }
    row.addEventListener('pointerup', finish);
    row.addEventListener('pointercancel', finish);
    row.addEventListener('lostpointercapture', event => { if (event.target === row) finish(event); });
    row.addEventListener('pointerleave', () => { if (!gesture?.dragging) gesture = null; });
    surface.addEventListener('click', event => {
      if (event.detail && performance.now() < ignoreClickUntil) event.stopPropagation();
    }, true);
  }

  function render(items) {
    const focused = document.activeElement;
    const focusedId = focused?.closest('.history-row')?.querySelector('.history-item').dataset.chatId;
    const revealId = revealed?.querySelector('.history-item').dataset.chatId;
    const ids = new Set(items.map(({ id }) => id));
    for (const id of selected) {
      if (!ids.has(id)) selected.delete(id);
    }
    reveal();
    list.replaceChildren();
    for (const item of items) {
      const row = document.createElement('li');
      row.className = 'history-row';
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'history-item';
      button.dataset.chatId = item.id;
      button.innerHTML = `<span class="history-icon">${icon('message', 17)}</span>
        <span class="history-item-copy"><strong></strong><time></time></span>
        <span class="history-indicator" aria-hidden="true">${icon('chevron', 15)}<span class="history-check">${icon('check', 15)}</span></span>`;
      const title = item.title || 'Диалог';
      button.querySelector('strong').textContent = keepShortWords(title);
      const date = new Date(item.updated_at);
      const time = button.querySelector('time');
      if (item.updated_at && Number.isFinite(date.getTime())) {
        time.dateTime = date.toISOString();
        time.textContent = dateFormat.format(date);
      } else time.hidden = true;
      button.addEventListener('click', () => activate(item.id));
      button.addEventListener('keydown', event => {
        if (!mobile.matches || event.key !== 'Delete' || deleting.has(item.id)) return;
        event.preventDefault();
        reveal(row);
        trash.focus({ preventScroll: true });
      });

      const trash = document.createElement('button');
      trash.type = 'button';
      trash.className = 'history-delete';
      trash.inert = true;
      trash.disabled = deleting.has(item.id);
      trash.setAttribute('aria-label', 'Удалить чат «' + title + '»');
      trash.innerHTML = icon('trash', 21);
      trash.addEventListener('click', () => deleteSessions([item.id]));

      const surface = document.createElement('div');
      surface.className = 'history-surface';
      surface.append(button);
      row.append(surface, trash);
      list.append(row);
      addSwipe(row, surface, item.id, trash);
      if (mobile.matches && item.id === revealId) reveal(row);
      if (focusedId === item.id) {
        let target = button;
        if (focused.matches('.history-delete') && row === revealed && !trash.disabled) target = trash;
        target.focus({ preventScroll: true });
      }
    }
    setActive(activeId);
    setSelecting(selecting && items.length > 0);
  }

  function setNotice(message, canRetry = false) {
    notice.textContent = keepShortWords(message);
    notice.hidden = !message;
    retry.hidden = !canRetry;
  }

  async function refresh(showLoading = false) {
    if (panel.hidden) return;
    listing?.abort();
    const controller = new AbortController();
    listing = controller;
    if (showLoading) setNotice('Загружаем чаты…');
    try {
      const data = await request('/chat/history', { body: { client_token: token }, signal: controller.signal });
      if (listing !== controller) return;
      if (!Array.isArray(data.sessions)) throw new Error('Invalid chat list');
      render(data.sessions);
      setNotice(data.sessions.length ? '' : 'Здесь появятся ваши диалоги.');
    } catch (error) {
      if (listing !== controller) return;
      render([]);
      if (error.status === 501) setNotice('Подключённый сервис не предоставляет историю чатов.');
      else setNotice('Не удалось загрузить чаты.', true);
    } finally {
      if (listing === controller) listing = null;
    }
  }

  function cancelOpening() {
    opening?.abort();
    opening = null;
    openStatus.hidden = true;
  }

  async function openSession(id) {
    if (deleting.has(id)) return;
    cancelOpening();
    if (id === activeId) {
      onOpen();
      return;
    }
    const controller = new AbortController();
    opening = controller;
    openStatus.textContent = 'Открываем диалог…';
    openStatus.hidden = false;
    try {
      const { session } = await request('/chat/history', {
        body: { client_token: token, session_id: id },
        signal: controller.signal
      });
      if (opening !== controller) return;
      if (session?.id !== id || !Array.isArray(session.messages)) throw new Error('Invalid chat history');
      cancelOpening();
      onOpen(session);
    } catch (error) {
      if (opening !== controller) return;
      opening = null;
      openStatus.textContent = keepShortWords(sessionUnavailable(error)
        ? 'Этот диалог больше недоступен.'
        : 'Не удалось открыть диалог. Выберите его ещё раз.');
    }
  }

  const findRow = id => list.querySelector(`.history-item[data-chat-id="${CSS.escape(id)}"]`)?.closest('.history-row');

  async function deleteSessions(ids) {
    if (!ids.length || deleting.size) return;
    cancelOpening();
    const focus = document.activeElement;
    for (const id of ids) {
      deleting.add(id);
      const trash = findRow(id)?.querySelector('.history-delete');
      if (trash) trash.disabled = true;
    }
    updateSelection();
    openStatus.textContent = ids.length === 1 ? 'Удаляем чат…' : 'Удаляем чаты…';
    openStatus.hidden = false;

    const results = await Promise.allSettled(ids.map(async id => {
      const data = await request('/chat/history/delete', { body: { client_token: token, session_id: id } });
      if (data.status !== 'deleted') throw new Error('Invalid deletion result');
    }));
    let removed = 0;
    for (const [index, result] of results.entries()) {
      const id = ids[index];
      const row = findRow(id);
      if (result.status === 'rejected') {
        const trash = row?.querySelector('.history-delete');
        if (trash) trash.disabled = false;
        continue;
      }
      removed++;
      selected.delete(id);
      onDelete(id);
      if (row === revealed) reveal();
      row?.remove();
    }
    deleting.clear();
    if (selecting && !selected.size) setSelecting(false);
    else updateSelection();
    if (panel.hidden) return;

    if (!focus?.isConnected || document.activeElement === document.body) {
      const retryDelete = !removed && focus?.isConnected && !focus.inert ? focus : null;
      const next = select.hidden ? list.querySelector('.history-item') || newChat : select;
      (retryDelete || next).focus({ preventScroll: true });
    }
    if (removed === ids.length) openStatus.textContent = removed === 1 ? 'Чат удалён.' : 'Чаты удалены.';
    else if (removed) openStatus.textContent = 'Часть чатов удалена. Повторите удаление остальных.';
    else if (results.every(result => result.reason?.status === 501)) openStatus.textContent = 'Подключённый сервис не поддерживает удаление чатов.';
    else openStatus.textContent = 'Не удалось удалить чаты. Попробуйте ещё раз.';
    openStatus.hidden = false;
    if (removed) refresh();
  }

  function dismissActions() {
    if (selecting) {
      setSelecting(false);
      select.focus({ preventScroll: true });
      return true;
    }
    if (!revealed) return false;
    revealed.querySelector('.history-item').focus({ preventScroll: true });
    reveal();
    return true;
  }

  function stop() {
    listing?.abort();
    listing = null;
    cancelOpening();
    reveal();
    setSelecting(false);
  }

  return { heading, refresh, setActive, cancelOpening, dismissActions, stop };
}
