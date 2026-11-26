/**
 * История заказов кофейни: фильтры по периоду и статусу, итоги, подгрузка страниц.
 * Состояние фильтров отражается в адресной строке — ссылку можно сохранить или переслать.
 */
document.addEventListener('alpine:init', () => {
  Alpine.data('orderHistory', () => ({
    loading: true,
    loadingMore: false,
    items: [],
    page: 1,
    pages: 1,
    total: 0,
    summary: { amount: 0, pieces: 0 },
    period: 'month',      // week | month | all | custom
    status: '',
    dateFrom: '',
    dateTo: '',

    periods: [
      { key: 'week', label: '7 дней' },
      { key: 'month', label: '30 дней' },
      { key: 'all', label: 'Всё время' },
      { key: 'custom', label: 'Период' },
    ],

    init() {
      // Восстанавливаем фильтры из адресной строки
      const q = new URLSearchParams(location.search);
      this.period = q.get('period') || 'month';
      this.status = q.get('status') || '';
      this.dateFrom = q.get('from') || '';
      this.dateTo = q.get('to') || '';
      this.load();
    },

    /** Диапазон дат доставки для выбранного периода (будущие доставки входят всегда). */
    range() {
      // «Сегодня» берём по Бишкеку, а не по часовому поясу телефона
      const today = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Bishkek' }).format(new Date());
      const ago = (n) => {
        const d = new Date(`${today}T00:00:00Z`);
        d.setUTCDate(d.getUTCDate() - n);
        return d.toISOString().slice(0, 10);
      };
      switch (this.period) {
        case 'week': return { from: ago(7), to: '' };
        case 'month': return { from: ago(30), to: '' };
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
      return p.toString();
    },

    syncUrl() {
      const p = new URLSearchParams();
      if (this.period !== 'month') p.set('period', this.period);
      if (this.status) p.set('status', this.status);
      if (this.period === 'custom') {
        if (this.dateFrom) p.set('from', this.dateFrom);
        if (this.dateTo) p.set('to', this.dateTo);
      }
      const qs = p.toString();
      history.replaceState(null, '', location.pathname + (qs ? `?${qs}` : ''));
    },

    async load() {
      if (this.period === 'custom' && this.dateFrom && this.dateTo && this.dateFrom > this.dateTo) {
        toast.warning('Дата «с» не может быть позже даты «по»');
        return;
      }
      this.loading = true;
      this.syncUrl();
      try {
        const data = await api.get(`/api/partner/orders?${this.query(1)}`);
        this.items = data.items;
        this.page = data.page;
        this.pages = data.pages;
        this.total = data.total;
        this.summary = data.summary;
      } catch (e) {
        toast.error(e.message);
      } finally {
        this.loading = false;
      }
    },

    async more() {
      this.loadingMore = true;
      try {
        const data = await api.get(`/api/partner/orders?${this.query(this.page + 1)}`);
        this.items = this.items.concat(data.items);
        this.page = data.page;
      } catch (e) {
        toast.error(e.message);
      } finally {
        this.loadingMore = false;
      }
    },

    setPeriod(key) { this.period = key; if (key !== 'custom') this.load(); },
    setStatus(s) { this.status = s; this.load(); },
    reset() { this.period = 'all'; this.status = ''; this.dateFrom = ''; this.dateTo = ''; this.load(); },

    // ---------- форматирование ----------
    money: (v) => fmt.money(v),
    dateLabel(iso) {
      const d = new Date(`${iso}T00:00:00`);
      return d.toLocaleDateString('ru-RU', { weekday: 'short', day: 'numeric', month: 'long' });
    },
    dayNum: (iso) => Number(iso.slice(8, 10)),
    monthShort(iso) {
      return new Date(`${iso}T00:00:00`).toLocaleDateString('ru-RU', { month: 'short' }).replace('.', '');
    },
    itemsPreview(o) {
      const names = o.items.map((i) => `${i.name} × ${i.quantity}`);
      return names.slice(0, 2).join(', ') + (names.length > 2 ? ` и ещё ${names.length - 2}` : '');
    },
  }));
});
