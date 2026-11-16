import { createHash, randomUUID } from 'node:crypto';
import { setTimeout } from 'node:timers/promises';
import { normalizePhone } from '../public/modules/phone.js';

export class HttpError extends Error {
  constructor(status, code) {
    super(code);
    this.status = status;
    this.code = code;
  }
}
const now = () => new Date().toISOString();
const topics = {
  snt: {
    title: 'Наладить сбор показаний в СНТ',
    marker: 'Учёт электроэнергии в СНТ',
    question: 'Сколько участков в СНТ и как сейчас собираете показания: вручную или удалённо?',
    recommendation: 'Рассмотреть АСКУЭ для удалённого сбора показаний.',
    answer: 'По вашему описанию стоит обсудить **автоматизированный сбор показаний (АСКУЭ)**. Начните со списка участков и приборов: какие счётчики уже есть и где показания приходится снимать вручную.\n\nСпециалист сможет уточнить, что использовать из имеющегося оборудования и какой способ сбора подойдёт вашему СНТ.',
    questions: 'Какие счётчики уже стоят и есть ли связь там, где снимают показания?'
  },
  accounting: {
    title: 'Наладить учёт электроэнергии на объекте',
    marker: 'Организация учёта',
    question: 'На каком объекте нужно наладить учёт, сколько точек и как сейчас собираете показания?',
    recommendation: 'Составить список точек учёта и обсудить удалённый сбор показаний.',
    answer: 'Для начала составьте **список точек учёта**: где установлены счётчики, где данные снимают вручную и где показаний не хватает. С этим списком можно обсудить автоматизированный сбор показаний со специалистом.',
    questions: 'Какое оборудование уже установлено и какие точки надо подключить в первую очередь?'
  },
  cost: {
    title: 'Разобраться с ростом расходов на электроэнергию',
    marker: 'Анализ расходов на электроэнергию',
    question: 'Уточните, пожалуйста: выросло потребление в кВт·ч, цена за кВт·ч или пока известно только, что увеличилась сумма счёта? Какой у вас объект?',
    recommendation: 'Сравнить потребление и начисления за сопоставимые периоды; обсудить учёт по точкам.',
    answer: 'Начните с двух показателей за одинаковые периоды: **объём потребления** и **сумма начислений**. Если вырос объём, полезно посмотреть, на каких участках и в какое время он изменился. Если объём прежний, стоит проверить начисления со специалистом.\n\nДля предметной консультации пригодятся счета за сравниваемые периоды и перечень точек учёта.',
    questions: 'За какие периоды сравниваются счета и есть ли раздельные показания по точкам?'
  },
  losses: {
    title: 'Найти участки возможных потерь электроэнергии',
    marker: 'Выявление потерь',
    question: 'Где заметили расхождение: на вводе или на отдельном участке? Есть ли показания на вводе и по отдельным точкам за один период?',
    recommendation: 'Сопоставить показания на вводе и в точках учёта за один период.',
    answer: 'Начните с **сопоставления показаний на вводе и по точкам учёта за один период**. Это поможет понять, где возникает расхождение и какие участки проверить первыми.\n\nЕсли часть показаний снимают вручную или не в один день, отметьте это для специалиста — так он сможет оценить, какие данные ещё нужны.',
    questions: 'За какой период доступны показания и по каким точкам их можно сопоставить?'
  },
  solar: {
    title: 'Оценить возможность установки солнечных панелей',
    marker: 'Запрос на солнечную электростанцию',
    question: 'Какой у вас объект, где он находится и в какое время суток потребляет больше всего энергии?',
    recommendation: 'Передать профиль потребления и данные объекта специалисту для оценки.',
    answer: 'Для предварительной оценки подготовьте **регион, площадку под установку и дневной профиль потребления**. По этим данным специалист сможет обсудить следующий шаг. Условия и сроки окупаемости зависят от объекта: для расчёта в демоверсии данных нет.',
    questions: 'Где можно разместить панели и есть ли помесячный или почасовой профиль потребления?'
  }
};
function classify(text) {
  if (/снт|садов|дачн/iu.test(text)) return 'snt';
  if (/потер|хищ|майнинг|расхожден|небаланс/iu.test(text)) return 'losses';
  if (/панел|солнечн|окупаемос/iu.test(text)) return 'solar';
  if (/сч[её]т\s+за|расход|подорож|рубл|тариф|начислен|плат[её]ж|электроэнерг.+дороже/iu.test(text)) return 'cost';
  if (/уч[её]т|сч[её]тчик|показани|аскуэ/iu.test(text)) return 'accounting';
  return null;
}
const consent = /(?:^|\s)(?:хочу (?:оставить|оформить) заявку|оставить заявку|оформим заявку|позвоните|перезвоните|свяжитесь со мной|нужен (?:менеджер|специалист))|^(?:да|согласен|согласна|оставлю)[.!\s]*$/iu;
const outside = /погод|пицц|рецепт|анекдот|код на (?:python|питон)|стих|футбол|президент|валют/iu;
const cancelLead = /^(?:передумал[аи]?|(?:отмени(?:те|ть)|не (?:нужна|хочу оформлять)) заявку)[.!\s]*$/iu;
const forbiddenDetail = /(?:точн\S* цен|сколько стоит|стои\S* в рублях|процент\S* эконом|гарант\S* эконом|за сколько окуп|пошагов\S* настрой|как настроить сч[её]тчик)/iu;

const validId = value => typeof value === 'string' && /^[a-zA-Z0-9_-]{1,100}$/.test(value);
const reqKey = (token, req, type) => JSON.stringify([type, token, req]);
const optional = value => typeof value === 'string' ? value.trim().slice(0, 120) : '';
function identify(body) {
  if (!validId(body.client_token) || !validId(body.request_id)) throw new HttpError(400, 'invalid_request');
  return { token: body.client_token, req: body.request_id };
}
function ownedSession(draft, sessionId, token) {
  if (!validId(sessionId)) throw new HttpError(410, 'session_unavailable');
  const session = Object.hasOwn(draft.sessions, sessionId) ? draft.sessions[sessionId] : null;
  if (!session || session.client !== token) throw new HttpError(410, 'session_unavailable');
  return session;
}

function activeSession(draft, sessionId, token) {
  const session = ownedSession(draft, sessionId, token);
  if (session.deleted_at) throw new HttpError(410, 'session_unavailable');
  return session;
}

function chatReply(draft, key, token, body, text, textHash, conversationKey) {
  const saved = draft.requests[key];
  if (!saved) return;
  const reply = saved.reply ?? saved;
  const session = activeSession(draft, reply.session_id, token);
  const previousMatch = saved.textHash === undefined
    ? session.messages[session.messages.findIndex(message => message.id === reply.message_id) - 1]?.text === text
    : saved.textHash === textHash;
  const sessionMatches = body.session_id != null
    ? body.session_id === reply.session_id
    : !body.conversation_id || draft.conversations[conversationKey] === reply.session_id;
  if (!previousMatch || !sessionMatches) throw new HttpError(409, 'request_id_conflict');
  return reply;
}

function chatHistoryAction(session) {
  if (session.lead_id) {
    const messageId = session.lead_message_id
      ?? session.messages.find(message => message.role === 'assistant' && message.text === 'Заявка оформлена.')?.id;
    return { type: 'lead_created', lead_id: session.lead_id, message_id: messageId };
  }
  if (session.form_open ?? session.stage === 'form') return { type: 'open_lead_form' };

  const messageId = session.offer_message_id
    ?? (session.stage === 'offer' ? session.messages.findLast(message => message.role === 'assistant')?.id : null);
  if (messageId) return { type: 'offer_lead', message_id: messageId };
}

function saveLead(draft, session, contact) {
  if (session.lead_id) return draft.leads[session.lead_id];
  const topic = topics[session.topic];
  const lead = {
    id: randomUUID(), session_id: session.id, created_at: now(), contact,
    summary: {
      need: topic?.title ?? 'Запрос на консультацию EnergyTool',
      context: session.notes?.join('\n') || 'Вводные предстоит уточнить.',
      recommendation: topic?.recommendation ?? 'Уточнить задачу и подобрать подходящий продукт.',
      open_questions: topic?.questions ?? 'Какой объект и какую задачу нужно решить?'
    }
  };
  session.lead_id = lead.id;
  session.stage = 'done';
  session.form_open = false;
  draft.leads[lead.id] = lead;
  session.updated_at = lead.created_at;
  return lead;
}
function respond(draft, session, text) {
  if (cancelLead.test(text) && (session.form_open || session.offer_message_id)) {
    session.stage = 'cancelled';
    session.form_open = false;
    return { answer: 'Продолжаем без заявки. Можете задать следующий вопрос.', action: { type: 'lead_cancelled' } };
  }
  const phone = normalizePhone(text);
  if (phone) {
    if (session.lead_id) return { answer: 'Заявка уже сохранена. Можете продолжить разговор.', action: { type: 'lead_created', lead_id: session.lead_id }, redacted: true };
    if (session.stage === 'form' || session.stage === 'offer' || session.form_open) {
      const lead = saveLead(draft, session, { phone, name: '', company: '' });
      return { answer: 'Телефон добавлен к заявке. Можете задать ещё один вопрос.', action: { type: 'lead_created', lead_id: lead.id }, redacted: true };
    }
    return { answer: 'Если хотите, чтобы специалист связался с вами, нажмите «Оставить заявку» и укажите номер в форме.', action: { type: 'offer_lead' }, redacted: true };
  }
  if (consent.test(text) && (!/^(?:да|согласен|согласна|оставлю)[.!\s]*$/iu.test(text) || ['offer','form'].includes(session.stage))) {
    if (session.lead_id) return { answer: 'Заявка уже сохранена. Можете продолжить разговор.', action: { type: 'lead_created', lead_id: session.lead_id } };
    session.stage = 'form';
    session.form_open = true;
    return { answer: 'Хорошо. Для заявки достаточно телефона; имя и компанию можно не указывать.', action: { type: 'open_lead_form' } };
  }
  if (outside.test(text)) {
    if (!session.lead_id && !session.form_open) session.stage = 'offer';
    return {
      answer: 'Я помогаю с задачами EnergyTool. По этому вопросу у меня нет сведений. Если у вас есть задача по электроэнергии, могу предложить связь со специалистом.',
      action: session.lead_id || session.form_open ? undefined : { type: 'offer_lead' }
    };
  }

  const inferred = classify(text);
  const target = session.topic && session.stage === 'clarify' && inferred === 'accounting' && !/отдельно|другой вопрос|сменим тем/iu.test(text) ? session.topic : inferred;
  if (target && target !== session.topic) {
    if (session.topic) session.topics[session.topic] = { notes: session.notes, stage: session.stage };
    const previous = session.topics[target];
    session.topic = target;
    session.notes = previous?.notes?.slice() ?? [];
    session.notes.push(text.slice(0, 500));
    session.stage = previous?.stage === 'clarify' ? 'clarify' : 'new';
  }
  const topic = topics[session.topic];
  if (forbiddenDetail.test(text)) {
    if (!session.lead_id && session.stage !== 'form') session.stage = 'offer';
    return {
      answer: 'В демонстрационных материалах нет проверенного ответа на этот вопрос. Могу оформить заявку для специалиста, чтобы он уточнил детали по вашему объекту.',
      action: session.lead_id ? undefined : { type: 'offer_lead' }
    };
  }
  if (!topic) return { answer: 'Расскажите немного подробнее: какой у вас объект и что нужно решить — понять рост расходов, наладить учёт или найти потери?' };
  if (session.stage === 'new') {
    session.stage = 'clarify';
    return { answer: topic.question };
  }
  if (!session.notes.includes(text.slice(0, 500))) {
    session.notes = [...session.notes.slice(0, 4), text.slice(0, 500)];
  }
  if (/сво[еёи]|уже (?:есть|стоят|установ)/iu.test(text) && /оборудован|сч[её]тчик/iu.test(text)) {
    if (!session.lead_id && session.stage !== 'form') session.stage = 'offer';
    return { answer: 'Зафиксирую, что у вас уже есть своё оборудование. Совместимость и возможность его использования лучше уточнить у инженера.', action: session.lead_id ? undefined : { type: 'offer_lead' } };
  }
  if (session.stage === 'clarify' && /^(?:не знаю|да|нет|не уверен(?:а)?|подскажите)[.!\s]*$/iu.test(text)) {
    return { answer: 'Можно начать с того, что известно сейчас. ' + topic.question };
  }
  if (!session.lead_id && session.stage !== 'form') session.stage = 'offer';
  return {
    answer: topic.answer + (session.lead_id ? '' : '\n\nЕсли хотите обсудить ваш объект с инженером, можно оставить заявку.'),
    marker: topic.marker,
    action: session.lead_id ? undefined : { type: 'offer_lead' }
  };
}
function pushMessage(session, role, text, meta) {
  const item = { id: randomUUID(), role, text, created_at: now(), ...meta };
  session.messages.push(item);
  session.updated_at = item.created_at;
  return item;
}

export function demoHandlers(store, delay) {
  async function chat(body, started) {
    const { token, req } = identify(body);
    const text = typeof body.text === 'string' ? body.text.trim() : '';
    if (!text) throw new HttpError(400, 'invalid_text');
    if (text.length > 2000) throw new HttpError(400, 'text_too_long');
    if (body.conversation_id !== undefined && !validId(body.conversation_id)) throw new HttpError(400, 'invalid_request');
    const key = reqKey(token, req, 'chat');
    const conversationKey = reqKey(token, body.conversation_id, 'conversation');
    const textHash = createHash('sha256').update(text).digest('hex');
    const replay = draft => chatReply(draft, key, token, body, text, textHash, conversationKey);
    const known = store.read(replay);
    if (known) return known;
    await setTimeout(delay);
    return store.change(draft => {
      const known = replay(draft);
      if (known) return known;
      let s;
      if (body.session_id != null) s = activeSession(draft, body.session_id, token);
      else if (body.conversation_id && draft.conversations[conversationKey]) {
        s = activeSession(draft, draft.conversations[conversationKey], token);
      } else {
        const id = randomUUID();
        s = draft.sessions[id] = { id, client: token, topic: null, topics: {}, notes: [], stage: 'new', created_at: now(), updated_at: now(), messages: [], lead_id: null };
        if (body.conversation_id) draft.conversations[conversationKey] = id;
      }
      const result = respond(draft, s, text);
      pushMessage(s, 'user', result.redacted ? '[Телефон указан в сообщении]' : text);
      const debug = {
        search: result.marker ? 'simulated' : 'not_used',
        processing_ms: Math.round(performance.now() - started),
        sources: result.marker ? [{ title: 'Демонстрационный сценарий', section: result.marker }] : []
      };
      const response = pushMessage(s, 'assistant', result.answer, { debug });
      if (result.action?.type === 'offer_lead') s.offer_message_id = response.id;
      if (['open_lead_form', 'lead_created', 'lead_cancelled'].includes(result.action?.type)) delete s.offer_message_id;
      if (result.action?.type === 'lead_created') s.lead_message_id ??= response.id;
      const reply = {
        session_id: s.id, message_id: response.id, created_at: response.created_at,
        answer: result.answer, action: result.action, debug
      };
      draft.requests[key] = { reply, textHash };
      return reply;
    });
  }

  function history({ client_token, session_id }) {
    return store.read(data => {
      if (session_id !== undefined) {
        const session = activeSession(data, session_id, client_token);
        return { session: { id: session.id, messages: session.messages, action: chatHistoryAction(session) } };
      }

      const sessions = Object.values(data.sessions)
        .filter(session => session.client === client_token && !session.deleted_at && session.messages.length)
        .map(session => {
          const firstMessage = session.messages.find(message => message.role === 'user');
          const title = firstMessage?.text.replace(/\s+/gu, ' ').trim() || 'Диалог';
          return { id: session.id, title: title.length > 96 ? title.slice(0, 95) + '…' : title, updated_at: session.updated_at };
        })
        .sort((a, b) => b.updated_at.localeCompare(a.updated_at));
      return { sessions };
    });
  }

  function deleteChat({ client_token, session_id }) {
    return store.change(draft => {
      const session = ownedSession(draft, session_id, client_token);
      session.deleted_at ??= now();
      return { status: 'deleted' };
    });
  }

  async function lead(body, cancel = false) {
    const { token, req } = identify(body);
    const key = reqKey(token, req, cancel ? 'cancel' : 'lead');
    const prepared = normalizePhone(body.phone);
    if (!cancel && !prepared) throw new HttpError(422, 'phone_invalid');
    await setTimeout(cancel ? Math.min(delay, 200) : Math.min(delay, 550));
    return store.change(draft => {
      const s = activeSession(draft, body.session_id, token);
      if (draft.requests[key]) return draft.requests[key];
      if (s.lead_id) return draft.requests[key] = { status: 'created', lead_id: s.lead_id };
      if (!s.form_open) throw new HttpError(409, 'lead_not_requested');
      if (cancel) {
        s.stage = 'cancelled';
        s.form_open = false;
        pushMessage(s, 'assistant', 'Продолжаем без заявки. Можете задать следующий вопрос.');
        return draft.requests[key] = { status: 'cancelled' };
      }
      const item = saveLead(draft, s, { phone: prepared, name: optional(body.name), company: optional(body.company) });
      s.lead_message_id = pushMessage(s, 'assistant', 'Заявка оформлена.').id;
      return draft.requests[key] = { status: 'created', lead_id: item.id };
    });
  }

  function review() {
    return store.read(data => ({
      sessions: Object.values(data.sessions).map(({ id, created_at, updated_at, messages, lead_id }) => ({ id, created_at, updated_at, messages, lead_id })),
      leads: Object.values(data.leads)
    }));
  }
  return { chat, lead, history, deleteChat, review };
}
