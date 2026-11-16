export const DEFAULT_MAX = 2000;

export class ApiError extends Error {
  constructor(status, code) {
    super(code || 'request_failed');
    this.status = status;
    this.code = code;
  }
}

export async function request(path, { body, signal, timeout = 10000 } = {}) {
  const response = await fetch('/api' + path, {
    method: body === undefined ? 'GET' : 'POST',
    signal: signal ? AbortSignal.any([signal, AbortSignal.timeout(timeout)]) : AbortSignal.timeout(timeout),
    credentials: 'same-origin',
    cache: 'no-store',
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body)
  });
  let data;
  try { data = await response.json(); }
  catch (error) {
    if (error?.name === 'AbortError' || error?.name === 'TimeoutError') throw error;
    throw new ApiError(response.status, 'invalid_response');
  }
  if (!response.ok) throw new ApiError(response.status, data?.error?.code);
  if (!data || typeof data !== 'object') throw new ApiError(response.status, 'invalid_response');
  return data;
}

export const sessionUnavailable = error => error?.code === 'session_unavailable' || error?.status === 410;
export const chatError = error => {
  if (sessionUnavailable(error)) return 'Этот диалог больше недоступен. Начните новый, чтобы продолжить.';
  if (error?.code === 'text_too_long') return 'Сообщение слишком длинное. Сократите его и отправьте снова.';
  if (error?.code === 'request_id_conflict') return 'Запрос уже использован. Отправьте сообщение заново.';
  if (error?.name === 'TimeoutError' || error?.status === 504) return 'Ответ не пришёл вовремя. Попробуйте ещё раз.';
  if (error?.status === 429) return 'Слишком много запросов. Повторите чуть позже.';
  return 'Не удалось получить ответ. Попробуйте ещё раз.';
};
