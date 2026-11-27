/**
 * Вкладка «Мои заявки»: отправленные заказы и их текущие статусы от цеха.
 * Фильтры — период и статус; у управляющего сети ещё и филиал («Все филиалы» по умолчанию).
 * Статистику и суммы за период кофейням не показываем.
 */
document.addEventListener('alpine:init', () => {
  Alpine.data('orderHistory', () => ({
    loading: true,
    loadingMore: false,
    items: [],
    page: 1,
    pages: 1,
    total: 0,
    period: 'upcoming',   // upcoming | week | month | all | custom
    status: '',
    branchFilter: '',     // '' — все филиалы сети (только для управляющего)
    dateFrom: '',
    dateTo: '',
    periods: [
      { key: 'upcoming', label: 'Предстоящие' },
      { key: 'week', label: '7 дней' },
      { key: 'month', label: '30 дней' },
      { key: 'all', label: 'Все' },
      { key: 'custom', label: 'Период' },
    ],

    get isManager() { return Alpine.store('branch').isManager; },

    init() {
      const q = new URLSearchParams(location.search);
      this.period = q.get('period') || 'upcoming';
      this.status = q.get('status') || '';
      this.dateFrom = q.get('from') || '';
      this.dateTo = q.get('to') || '';
      if (q.get('toast')) history.replaceState(null, '', location.pathname);
      this.load();
    },

    today() { return new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Bishkek' }).format(new Date()); },
    shift(days) {
      const d = new Date(`${this.today()}T00:00:00Z`);
      d.setUTCDate(d.getUTCDate() + days);
      return d.toISOString().slice(0, 10);
    },
    range() {
      switch (this.period) {
        case 'upcoming': return { from: this.shift(1), to: '' };
        case 'week': return { from: this.shift(-7), to: '' };
        case 'month': return { from: this.shift(-30), to: '' };
        case 'custom': return { from: this.dateFrom, to: this.dateTo };
        default: return { from: '', to: '' };
      }
    },
    query(page) {
      const { from, to } = this.range();
      const p = new URLSearchParams({ page, per_page: 15 });
      if (from) p.set('date_from', from);
      if (to) p.set('date_to', to);
      if (this.status) p.set('status', this.status);
      if (this.isManager && this.branchFilter) p.set('branch_id', this.branchFilter);
      return p.toString();
    },
    async load() {
      if (this.period === 'custom' && this.dateFrom && this.dateTo && this.dateFrom > this.dateTo) {
        toast.warning('Дата «с» не может быть позже даты «по»');
        return;
      }
      this.loading = true;
      try {
        const data = await api.get(`/api/app/orders?${this.query(1)}`);
        this.items = data.items;
        this.page = data.page;
        this.pages = data.pages;
        this.total = data.total;
      } catch (e) { toast.error(e.message); } finally { this.loading = false; }
    },
    async more() {
      this.loadingMore = true;
      try {
        const data = await api.get(`/api/app/orders?${this.query(this.page + 1)}`);
        this.items = this.items.concat(data.items);
        this.page = data.page;
      } catch (e) { toast.error(e.message); } finally { this.loadingMore = false; }
    },
    setPeriod(key) { this.period = key; if (key !== 'custom') this.load(); },
    setStatus(s) { this.status = s; this.load(); },
    reset() { this.period = 'all'; this.status = ''; this.branchFilter = ''; this.load(); },

    dateLabel(iso) {
      return new Date(`${iso}T00:00:00`).toLocaleDateString('ru-RU', { weekday: 'short', day: 'numeric', month: 'long' });
    },
    dayNum: (iso) => Number(iso.slice(8, 10)),
    monthShort: (iso) => new Date(`${iso}T00:00:00`).toLocaleDateString('ru-RU', { month: 'short' }).replace('.', ''),
    itemsPreview(o) {
      const names = o.items.map((i) => `${i.name} × ${i.quantity}`);
      return names.slice(0, 2).join(', ') + (names.length > 2 ? ` и ещё ${names.length - 2}` : '');
    },
  }));
});
