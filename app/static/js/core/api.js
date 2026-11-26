/**
 * Обёртка над fetch для JSON API BULO.
 * - отправляет и принимает JSON;
 * - при 401 (сессия истекла) перенаправляет на страницу входа;
 * - текст ошибки сервера (`detail`) выбрасывает как Error — его удобно показать в toast.
 *
 *   const data = await api.post('/api/orders', payload);
 */
window.api = (() => {
  async function request(method, url, body) {
    const opts = {
      method,
      headers: { Accept: 'application/json' },
      credentials: 'same-origin',
    };
    if (body !== undefined) {
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(body);
    }

    let res;
    try {
      res = await fetch(url, opts);
    } catch {
      throw new Error('Нет связи с сервером. Проверьте интернет');
    }

    const isJson = (res.headers.get('content-type') || '').includes('application/json');
    const data = isJson ? await res.json() : null;

    if (!res.ok) {
      if (res.status === 401 && !url.includes('/auth/login')) {
        window.location.href = '/login';
      }
      const err = new Error((data && data.detail) || `Ошибка сервера (${res.status})`);
      err.status = res.status;
      err.data = data;
      throw err;
    }
    return data;
  }

  return {
    get: (url) => request('GET', url),
    post: (url, body) => request('POST', url, body ?? {}),
    put: (url, body) => request('PUT', url, body ?? {}),
    patch: (url, body) => request('PATCH', url, body ?? {}),
    del: (url) => request('DELETE', url),
  };
})();
