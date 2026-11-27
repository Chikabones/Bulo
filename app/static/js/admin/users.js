/**
 * Пользователи (руководство): все аккаунты, создание с выдачей пароля (один раз),
 * сброс пароля, отключение. Регистрации «с улицы» нет — аккаунты появляются только здесь
 * (и у управляющих сетей — для бариста своих точек).
 */
document.addEventListener('alpine:init', () => {
  const EMPTY = { full_name: '', role: 'branch_staff', network_id: '', branch_id: '', phone: '+996 ', login: '' };

  Alpine.data('usersAdmin', (opts) => ({
    ...accessMixin(),
    loading: true,
    items: [],
    roles: opts.roles,
    networks: [],
    branches: [],
    roleFilter: '',
    networkFilter: '',
    search: '',
    form: { ...EMPTY },
    formOpen: false,
    errors: {},
    saving: false,

    async init() {
      const q = new URLSearchParams(location.search);
      this.roleFilter = q.get('role') || '';
      this.networkFilter = q.get('network') || '';
      try {
        const ref = await api.get('/api/admin/networks-brief');
        this.networks = ref.networks;
        this.branches = ref.branches;
      } catch (e) { toast.error(e.message); }
      await this.load();
    },
    async load() {
      this.loading = true;
      const p = new URLSearchParams();
      if (this.roleFilter) p.set('role', this.roleFilter);
      if (this.networkFilter) p.set('network_id', this.networkFilter);
      try { this.items = (await api.get(`/api/admin/users?${p}`)).items; }
      catch (e) { toast.error(e.message); } finally { this.loading = false; }
    },
    get filtered() {
      const q = this.search.trim().toLowerCase();
      return this.items.filter((u) => !q || [u.full_name, u.login, u.network || '', u.branch || ''].some((s) => s.toLowerCase().includes(q)));
    },
    get chainNetworks() { return this.networks.filter((n) => n.is_chain); },
    get formBranches() {
      return this.branches.filter((b) => b.is_active && (!this.form.network_id || b.network_id === Number(this.form.network_id)));
    },

    openCreate() {
      this.form = { ...EMPTY, role: this.roleFilter || 'branch_staff', network_id: this.networkFilter || '' };
      this.errors = {};
      this.formOpen = true;
    },
    validate() {
      const f = this.form, e = {};
      if (f.full_name.trim().length < 2) e.full_name = 'ФИО сотрудника';
      if (f.role === 'network_manager' && !f.network_id) e.network_id = 'Выберите сеть';
      if (f.role === 'branch_staff' && !f.branch_id) e.branch_id = 'Выберите филиал';
      if (f.phone.replace(/\D/g, '').length > 3 && !this.phoneOk(f.phone)) e.phone = 'Формат: +996 XXX XXX XXX';
      if (f.login && !/^[a-z0-9_.-]{3,40}$/i.test(f.login)) e.login = '3–40 латинских букв, цифр, _ . -';
      this.errors = e;
      return !Object.keys(e).length;
    },
    async save() {
      if (!this.validate()) return;
      this.saving = true;
      const f = this.form;
      try {
        const r = await api.post('/api/admin/users', {
          full_name: f.full_name, role: f.role, login: f.login || null,
          phone: f.phone.replace(/\D/g, '').length > 3 ? f.phone : null,
          network_id: f.role === 'network_manager' ? Number(f.network_id) : null,
          branch_id: f.role === 'branch_staff' ? Number(f.branch_id) : null,
        });
        this.formOpen = false;
        this.showCredentials(r.credentials, `${r.user.full_name} — ${r.user.role_label}`);
        await this.load();
      } catch (e) { toast.error(e.message); } finally { this.saving = false; }
    },
    async reset(u) {
      try {
        const r = await api.post(`/api/admin/users/${u.id}/reset-password`);
        this.showCredentials(r.credentials, u.full_name);
      } catch (e) { toast.error(e.message); }
    },
    async toggle(u) {
      try {
        await api.patch(`/api/admin/users/${u.id}/active`, { is_active: !u.is_active });
        toast.success(u.is_active ? `${u.full_name}: доступ отключён` : `${u.full_name}: доступ включён`);
        await this.load();
      } catch (e) { toast.error(e.message); }
    },
    roleBadge(role) {
      return { director: 'badge-in_production', deputy: 'badge-in_production', workshop: 'badge-ready',
               network_manager: 'badge-accepted', branch_staff: 'badge-plain bg-[var(--surface-2)] text-[var(--ink-2)]' }[role];
    },
  }));
});
