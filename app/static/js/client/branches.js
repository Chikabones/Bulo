/**
 * Вкладка «Филиалы» управляющего сети.
 *  - список точек своей сети с бариста;
 *  - «+ Добавить филиал» (название, адрес в Бишкеке, телефон, примечание для курьера);
 *  - правка и временное отключение точки;
 *  - выдача логина/пароля бариста, привязанного строго к этой точке.
 * Сервер принимает изменения только для филиалов СВОЕЙ сети (network_id из учётной записи).
 */
document.addEventListener('alpine:init', () => {
  const EMPTY = { name: '', address: 'г. Бишкек, ', phone: '+996 ', delivery_notes: '' };

  Alpine.data('myBranches', () => ({
    ...accessMixin(),
    loading: true,
    items: [],
    form: { ...EMPTY },
    editId: null,
    formOpen: false,
    staffFor: null,          // филиал, для которого выдаём доступ
    staffForm: { full_name: '', phone: '+996 ', login: '' },
    confirmOff: null,
    saving: false,
    errors: {},

    async init() { await this.load(); },
    async load() {
      this.loading = true;
      try { this.items = await api.get('/api/app/branches'); } catch (e) { toast.error(e.message); }
      finally { this.loading = false; }
    },

    // ---------- филиал ----------
    openCreate() { this.editId = null; this.form = { ...EMPTY }; this.errors = {}; this.formOpen = true; },
    openEdit(b) {
      this.editId = b.id;
      this.form = { name: b.name, address: b.address, phone: this.phoneFmt(b.phone), delivery_notes: b.delivery_notes };
      this.errors = {};
      this.formOpen = true;
    },
    validate() {
      const e = {};
      if (this.form.name.trim().length < 2) e.name = 'Название точки, например «Чуй, 147»';
      if (this.form.address.trim().length < 5) e.address = 'Укажите адрес доставки';
      if (!this.phoneOk(this.form.phone)) e.phone = 'Формат: +996 XXX XXX XXX';
      this.errors = e;
      return !Object.keys(e).length;
    },
    async save() {
      if (!this.validate()) return;
      this.saving = true;
      try {
        if (this.editId) await api.put(`/api/app/branches/${this.editId}`, this.form);
        else await api.post('/api/app/branches', this.form);
        toast.success(this.editId ? 'Филиал сохранён' : `Филиал «${this.form.name}» добавлен. Выдайте доступ бариста`, 6000);
        this.formOpen = false;
        await this.load();
        this.refreshSwitcher();
      } catch (e) { toast.error(e.message); } finally { this.saving = false; }
    },
    async setActive(b, active) {
      try {
        await api.patch(`/api/app/branches/${b.id}/active`, { is_active: active });
        active ? toast.success(`«${b.name}» снова работает`) : toast.warning(`«${b.name}» отключён: заказы и вход бариста недоступны`);
        this.confirmOff = null;
        await this.load();
        this.refreshSwitcher();
      } catch (e) { toast.error(e.message); }
    },
    /** Обновить список филиалов в переключателе шапки без перезагрузки страницы. */
    refreshSwitcher() {
      const store = Alpine.store('branch');
      store.list = this.items.map((b) => ({ id: b.id, name: b.name, display_name: b.display_name, is_active: b.is_active }));
    },

    // ---------- бариста ----------
    openStaff(b) { this.staffFor = b; this.staffForm = { full_name: '', phone: '+996 ', login: '' }; this.errors = {}; },
    async createStaff() {
      const f = this.staffForm, e = {};
      if (f.full_name.trim().length < 2) e.full_name = 'Имя сотрудника';
      if (f.phone.replace(/\D/g, '').length > 3 && !this.phoneOk(f.phone)) e.phone = 'Формат: +996 XXX XXX XXX';
      if (f.login && !/^[a-z0-9_.-]{3,40}$/i.test(f.login)) e.login = '3–40 латинских букв, цифр, _ . -';
      this.errors = e;
      if (Object.keys(e).length) return;
      this.saving = true;
      try {
        const body = { full_name: f.full_name, role: 'branch_staff', branch_id: this.staffFor.id,
                       phone: f.phone.replace(/\D/g, '').length > 3 ? f.phone : null, login: f.login || null };
        const r = await api.post('/api/app/staff', body);
        const name = `${r.user.full_name} (${this.staffFor.name})`;
        this.staffFor = null;
        this.showCredentials(r.credentials, name);
        await this.load();
      } catch (err) { toast.error(err.message); } finally { this.saving = false; }
    },
    async resetStaff(u) {
      try {
        const r = await api.post(`/api/app/staff/${u.id}/reset-password`);
        this.showCredentials(r.credentials, u.full_name);
      } catch (e) { toast.error(e.message); }
    },
    async toggleStaff(u) {
      try {
        await api.patch(`/api/app/staff/${u.id}/active`, { is_active: !u.is_active });
        toast.success(u.is_active ? `Доступ ${u.full_name} отключён` : `Доступ ${u.full_name} включён`);
        await this.load();
      } catch (e) { toast.error(e.message); }
    },
  }));
});
