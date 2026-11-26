/**
 * Управление кофейнями-партнёрами (админ).
 * Компонент partnerForm используется и на странице списка, и в карточке кофейни.
 * Открытый пароль приходит с сервера один раз (создание / сброс) и показывается в окне «Доступ».
 */
document.addEventListener('alpine:init', () => {
  const EMPTY = { name: '', legal_name: '', address: 'г. Бишкек, ', delivery_notes: '', contact_person: '',
    phone: '+996 ', email: '', route_order: 0, login: '' };

  /** Общая логика: форма кофейни, блокировка, сброс пароля, окно с доступом. */
  const partnerActions = () => ({
    form: { ...EMPTY },
    editId: null,
    formOpen: false,
    saving: false,
    errors: {},
    credentials: null,     // { login, password, name } — показываем один раз
    confirmBlock: null,

    validate() {
      const f = this.form, e = {};
      if (f.name.trim().length < 2) e.name = 'Укажите название';
      if (f.address.trim().length < 5) e.address = 'Укажите адрес доставки';
      if (f.contact_person.trim().length < 2) e.contact_person = 'Укажите контактное лицо';
      const digits = f.phone.replace(/\D/g, '').replace(/^996/, '').replace(/^0/, '');
      if (digits.length !== 9) e.phone = 'Формат: +996 XXX XXX XXX';
      if (f.email && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(f.email)) e.email = 'Некорректный e-mail';
      if (f.login && !/^[a-z0-9_.-]{3,40}$/i.test(f.login)) e.login = '3–40 латинских букв, цифр, _ . -';
      this.errors = e;
      return !Object.keys(e).length;
    },

    body() {
      const b = { ...this.form, route_order: Number(this.form.route_order) || 0 };
      if (this.editId) delete b.login;
      return b;
    },

    async submitForm(onSaved) {
      if (!this.validate()) return;
      this.saving = true;
      try {
        if (this.editId) {
          const p = await api.put(`/api/admin/partners/${this.editId}`, this.body());
          toast.success(`Данные «${p.name}» сохранены`);
          onSaved && onSaved(p);
        } else {
          const res = await api.post('/api/admin/partners', this.body());
          this.credentials = { ...res.credentials, name: res.partner.name };
          toast.success(`Кофейня «${res.partner.name}» добавлена`);
          onSaved && onSaved(res.partner);
        }
        this.formOpen = false;
      } catch (e) { toast.error(e.message); } finally { this.saving = false; }
    },

    async setActive(p, active) {
      try {
        const upd = await api.patch(`/api/admin/partners/${p.id}/status`, { is_active: active });
        Object.assign(p, upd);
        active ? toast.success(`«${p.name}» разблокирована`) : toast.warning(`«${p.name}» заблокирована — вход и заказы недоступны`);
      } catch (e) { toast.error(e.message); } finally { this.confirmBlock = null; }
    },

    async resetPassword(p) {
      try {
        const res = await api.post(`/api/admin/partners/${p.id}/reset-password`);
        this.credentials = { ...res.credentials, name: p.name };
      } catch (e) { toast.error(e.message); }
    },

    async copy(text, what) {
      try { await navigator.clipboard.writeText(text); toast.success(`${what} скопирован`); }
      catch { toast.warning('Не удалось скопировать — выделите текст вручную'); }
    },
    credentialsText() {
      const c = this.credentials;
      return c ? `BULO B2B — доступ для «${c.name}»\nАдрес: ${location.origin}/login\nЛогин: ${c.login}\nПароль: ${c.password}` : '';
    },

    money: (v) => fmt.money(v),
    phone(v) { const d = (v || '').replace(/\D/g, ''); return d.length === 12 ? `+996 ${d.slice(3, 6)} ${d.slice(6, 9)} ${d.slice(9)}` : v; },
    ago(iso) {
      if (!iso) return 'ещё не входил';
      return new Date(iso).toLocaleString('ru-RU', { timeZone: 'Asia/Bishkek', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
    },
    dateShort(iso) { return iso ? new Date(`${iso}T00:00:00`).toLocaleDateString('ru-RU', { day: 'numeric', month: 'long' }) : '—'; },
  });

  // ---------- Список кофеен ----------
  Alpine.data('partnersAdmin', () => ({
    ...partnerActions(),
    loading: true,
    items: [],
    search: '',
    filter: 'all',

    async init() { await this.load(); },
    async load() {
      this.loading = true;
      try { this.items = await api.get('/api/admin/partners'); } catch (e) { toast.error(e.message); } finally { this.loading = false; }
    },
    get filtered() {
      const q = this.search.trim().toLowerCase();
      return this.items.filter((p) =>
        (!q || [p.name, p.address, p.contact_person, p.login || ''].some((s) => s.toLowerCase().includes(q))) &&
        (this.filter === 'all' || (this.filter === 'active' ? p.is_active : !p.is_active)));
    },
    get totals() {
      return {
        active: this.items.filter((p) => p.is_active).length,
        amount: this.items.reduce((s, p) => s + p.amount_30, 0),
        orders: this.items.reduce((s, p) => s + p.orders_30, 0),
      };
    },
    openCreate() { this.editId = null; this.form = { ...EMPTY, route_order: this.items.length + 1 }; this.errors = {}; this.formOpen = true; },
    save() { this.submitForm(() => this.load()); },
  }));

  // ---------- Карточка кофейни ----------
  Alpine.data('partnerCard', (partner) => ({
    ...partnerActions(),
    p: partner,
    openEdit() {
      this.editId = this.p.id;
      this.form = { ...EMPTY, ...this.p, phone: this.phone(this.p.phone) };
      this.errors = {};
      this.formOpen = true;
    },
    save() { this.submitForm((upd) => { Object.assign(this.p, upd); setTimeout(() => location.reload(), 600); }); },
  }));
});
