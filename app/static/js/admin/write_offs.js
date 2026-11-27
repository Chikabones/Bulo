/**
 * Списания по точкам (цех и руководство): фильтры по периоду, сети и филиалу,
 * таблица строк и итоги по позициям / филиалам / причинам, выгрузка в Excel и PDF.
 */
document.addEventListener('alpine:init', () => {
  Alpine.data('writeOffsReport', (opts) => ({
    loading: true,
    data: null,
    networks: [],
    branches: [],
    period: 'today',        // today | yesterday | week | month | custom
    dateFrom: opts.today,
    dateTo: opts.today,
    networkId: '',
    branchId: '',
    view: 'rows',           // rows | products | branches | reasons

    async init() {
      try {
        const ref = await api.get('/api/admin/networks-brief');
        this.networks = ref.networks;
        this.branches = ref.branches;
      } catch (e) { toast.error(e.message); }
      this.setPeriod('today');
    },

    shift(days) {
      const d = new Date(`${opts.today}T00:00:00Z`);
      d.setUTCDate(d.getUTCDate() - days);
      return d.toISOString().slice(0, 10);
    },
    setPeriod(p) {
      this.period = p;
      const map = { today: [0, 0], yesterday: [1, 1], week: [6, 0], month: [29, 0] };
      if (map[p]) { this.dateFrom = this.shift(map[p][0]); this.dateTo = this.shift(map[p][1]); }
      this.load();
    },
    get branchOptions() {
      return this.networkId ? this.branches.filter((b) => b.network_id === Number(this.networkId)) : this.branches;
    },
    onNetwork() { this.branchId = ''; this.load(); },

    params() {
      const p = new URLSearchParams({ date_from: this.dateFrom, date_to: this.dateTo });
      if (this.networkId) p.set('network_id', this.networkId);
      if (this.branchId) p.set('branch_id', this.branchId);
      return p.toString();
    },
    async load() {
      if (this.dateFrom > this.dateTo) return toast.warning('Дата «с» позже даты «по»');
      this.loading = true;
      try { this.data = await api.get(`/api/admin/write-offs?${this.params()}`); }
      catch (e) { toast.error(e.message); } finally { this.loading = false; }
    },
    exportUrl(ext) { return `/admin/export/write-offs.${ext}?${this.params()}`; },

    get maxProduct() { return this.data && this.data.by_product.length ? this.data.by_product[0].quantity : 1; },
    money: (v) => fmt.money(v),
  }));
});
