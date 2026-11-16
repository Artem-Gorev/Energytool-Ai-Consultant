import { HttpError } from './demo.mjs';

export function projectApi(base, contract, timeout, reviewToken) {
  const service = new URL(base);
  if (!['http:', 'https:'].includes(service.protocol) || service.username || service.password || service.search || service.hash) {
    throw new Error('PROJECT_API_URL must be an HTTP(S) base URL without credentials, query or fragment');
  }
  const extended = contract === 'extended';
  async function proxy(route, body) {
    let response, data;
    const headers = {};
    if (body !== undefined) headers['Content-Type'] = 'application/json';
    if (route === '/review' && reviewToken) headers.Authorization = 'Bearer ' + reviewToken;
    try {
      response = await fetch(service.href.replace(/\/+$/, '') + route, {
        method: body === undefined ? 'GET' : 'POST',
        redirect: 'error',
        headers,
        body: body === undefined ? undefined : JSON.stringify(body),
        signal: AbortSignal.timeout(timeout)
      });
      data = await response.json().catch(() => null);
    } catch (error) {
      throw new HttpError(error.name === 'TimeoutError' ? 504 : 502, 'project_api_failed');
    }
    if (response.status === 410 || data?.error?.code === 'session_unavailable') throw new HttpError(410, 'session_unavailable');
    if (route.startsWith('/chat/history') && [404, 405, 501].includes(response.status)) throw new HttpError(501, 'not_supported');
    if (response.status === 429) throw new HttpError(429, 'rate_limit');
    if (response.status === 409 && ['lead_not_requested', 'request_id_conflict'].includes(data?.error?.code)) {
      throw new HttpError(409, data.error.code);
    }
    if (response.status === 504 && data?.error?.code === 'consultant_timeout') throw new HttpError(504, data.error.code);
    if (response.status === 503 && data?.error?.code === 'consultant_unavailable') throw new HttpError(503, data.error.code);
    if (data?.error?.code === 'phone_invalid' && response.status === 422) throw new HttpError(422, 'phone_invalid');
    if (data?.error?.code === 'text_too_long' && response.status === 400) throw new HttpError(400, 'text_too_long');
    if (!response.ok || !data || typeof data !== 'object') throw new HttpError(502, 'project_api_failed');
    return data;
  }
  return {
    extended,
    chat: body => proxy('/chat', extended ? body : { client_token: body.client_token, session_id: body.session_id ?? null, text: body.text }),
    history: body => {
      if (!extended) throw new HttpError(501, 'not_supported');
      return proxy('/chat/history', body);
    },
    deleteChat: body => {
      if (!extended) throw new HttpError(501, 'not_supported');
      return proxy('/chat/history/delete', body);
    },
    lead: (body, cancel) => {
      if (!extended) throw new HttpError(501, 'not_supported');
      return proxy(cancel ? '/lead/cancel' : '/lead', body);
    },
    review: () => {
      if (!extended) throw new HttpError(501, 'not_supported');
      return proxy('/review');
    }
  };
}
