/**
 * Сети и филиалы (руководство): создание и правка сетей, филиалов (в т.ч. новых,
 * добавленных управляющими), блокировка, выдача доступа бариста конкретной точки.
 */
document.addEventListener('alpine:init', () => {
  const NET = { name: '', kind: 'chain', contact_person: '', phone: '' };
  const BR = { network_id: '', name: '', address: 'г. Бишкек, ', phone: '+996 ', legal_name: '', delivery_notes: '',
               contact_person: '', route_order: '' };

  Alpine.data('networksAdmin', () => ({
    ...accessMixin(),
    loading: true,
    networks: [],
    branches: [],
    search: '',
    netForm: { ...NET }, netEdit: null, netOpen: false,
    brForm: { ...BR }, brEdit: null, brOpen: false,
    staffFor: null, staffForm: { full_name: '', phone: '+996 ', login: '' },
    errors: {},
    saving: false,

    async init() { await this.load(); },
    async load() {
      this.loading = true;
      try {
        [this.networks, this.branches] = await Promise.all([api.get('/api/admin/networks'), api.get('/api/admin/branches')]);
      } catch (e) { toast.error(e.message); } finally { this.loading = false; }
    },
    branchesOf(n) {
      const q = this.search.trim().toLowerCase();
      return this.branches.filter((b) => b.network_id === n.id &&
        (!q || [b.name, b.address, b.network].some((s) => s.toLowerCase().includes(q))));
    },
    get visibleNetworks() {
      const q = this.search.trim().toLowerCase();
      return this.networks.filter((n) => !q || n.name.toLowerCase().includes(q) || this.branchesOf(n).length);
    },
    get totals() {
      return { networks: this.networks.length, branches: this.branches.length,
               active: this.branches.filter((b) => b.is_active).length };
    },

    // ---------- сеть ----------
    openNet(n = null) {
      this.netEdit = n ? n.id : null;
      this.netForm = n ? { name: n.name, kind: n.kind, contact_person: n.contact_person, phone: this.phoneFmt(n.phone) === '—' ? '' : this.phoneFmt(n.phone) } : { ...NET };
      this.errors = {};
      this.netOpen = true;
    },
    async saveNet() {
      if (this.netForm.name.trim().length < 2) { this.errors = { name: 'Название сети' }; return; }
      this.saving = true;
      try {
        const body = { ...this.netForm, phone: this.netForm.phone || null };
        if (this.netEdit) await api.put(`/api/admin/networks/${this.netEdit}`, body);
        else await api.post('/api/admin/networks', body);
        toast.success('Сеть сохранена');
        this.netOpen = false;
        await this.load();
      } catch (e) { toast.error(e.message); } finally { this.saving = false; }
    },
    async toggleNet(n) {
      try {
        await api.patch(`/api/admin/networks/${n.id}/active`, { is_active: !n.is_active });
        n.is_active ? toast.warning(`«${n.name}» заблокирована: вход всех сотрудников сети закрыт`) : toast.success(`«${n.name}» разблокирована`);
        await this.load();
      } catch (e) { toast.error(e.message); }
    },

    // ---------- филиал ----------
    openBranch(n, b = null) {
      this.brEdit = b ? b.id : null;
      this.brForm = b ? { network_id: b.network_id, name: b.name, address: b.address, phone: this.phoneFmt(b.phone),
                          legal_name: b.legal_name, delivery_notes: b.delivery_notes, contact_person: b.contact_person,
                          route_order: b.route_order }
                      : { ...BR, network_id: n.id };
      this.errors = {};
      this.brOpen = true;
    },
    async saveBranch() {
      const f = this.brForm, e = {};
      if (f.name.trim().length < 2) e.name = 'Название точки';
      if (f.address.trim().length < 5) e.address = 'Адрес доставки';
      if (!this.phoneOk(f.phone)) e.phone = 'Формат: +996 XXX XXX XXX';
      this.errors = e;
      if (Object.keys(e).length) return;
      this.saving = true;
      try {
        const body = { ...f, network_id: Number(f.network_id), route_order: f.route_order === '' ? null : Number(f.route_order) };
        if (this.brEdit) await api.put(`/api/admin/branches/${this.brEdit}`, body);
        else await api.post('/api/admin/branches', body);
        toast.success('Филиал сохранён');
        this.brOpen = false;
        await this.load();
      } catch (err) { toast.error(err.message); } finally { this.saving = false; }
    },
    async toggleBranch(b) {
      try {
        await api.patch(`/api/admin/branches/${b.id}/active`, { is_active: !b.is_active });
        toast.success(b.is_active ? `«${b.display_name}» отключён` : `«${b.display_name}» включён`);
        await this.load();
      } catch (e) { toast.error(e.message); }
    },

    // ---------- доступ бариста ----------
    openStaff(b) { this.staffFor = b; this.staffForm = { full_name: '', phone: '+996 ', login: '' }; this.errors = {}; },
    async createStaff() {
      const f = this.staffForm;
      if (f.full_name.trim().length < 2) { this.errors = { full_name: 'Имя сотрудника' }; return; }
      this.saving = true;
      try {
        const r = await api.post('/api/admin/users', {
          full_name: f.full_name, role: 'branch_staff', branch_id: this.staffFor.id,
          phone: f.phone.replace(/\D/g, '').length > 3 ? f.phone : null, login: f.login || null,
        });
        const name = `${r.user.full_name} (${this.staffFor.display_name})`;
        this.staffFor = null;
        this.showCredentials(r.credentials, name);
        await this.load();
      } catch (e) { toast.error(e.message); } finally { this.saving = false; }
    },
  }));
});
