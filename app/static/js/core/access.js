/**
 * Общая логика окна «Доступ выдан»: логин и пароль показываются ОДИН раз
 * (сервер хранит только bcrypt-хэш). Подмешивается в компоненты:
 *   Alpine.data('x', () => ({ ...accessMixin(), ... }))
 */
window.accessMixin = () => ({
  credentials: null,   // { login, password, name }

  showCredentials(creds, name) { this.credentials = { ...creds, name }; },
  async copy(text, what) {
    try { await navigator.clipboard.writeText(text); toast.success(`${what} скопирован`); }
    catch { toast.warning('Не удалось скопировать — выделите текст вручную'); }
  },
  credentialsText() {
    const c = this.credentials;
    return c ? `BULO — доступ: ${c.name}\nАдрес: ${location.origin}/login\nЛогин: ${c.login}\nПароль: ${c.password}` : '';
  },
  phoneFmt(v) {
    const d = (v || '').replace(/\D/g, '');
    return d.length === 12 ? `+996 ${d.slice(3, 6)} ${d.slice(6, 9)} ${d.slice(9)}` : (v || '—');
  },
  lastLogin(iso) {
    if (!iso) return 'ещё не входил';
    return new Date(iso).toLocaleString('ru-RU', { timeZone: 'Asia/Bishkek', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
  },
  /** Проверка телефона КР на клиенте (сервер проверяет так же). */
  phoneOk(v) { return v.replace(/\D/g, '').replace(/^996/, '').replace(/^0/, '').length === 9; },
});
