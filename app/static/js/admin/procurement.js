/**
 * Калькулятор закупки сырья (админ).
 * Расчёт выполняет сервер (app/services/procurement_service.py) — при каждом изменении даты,
 * страхового запаса или остатка «Есть на складе» запрос отправляется заново (с задержкой 300 мс).
 */
document.addEventListener('alpine:init', () => {
  Alpine.data('procurementCalc', (opts) => ({
    date: opts.date,
    chips: dateChips(opts.today),
    safety: opts.safety,
    presets: [0, 5, 10, 15],
    stock: {},             // ручные остатки: ingredient_id → количество
    result: null,
    loading: true,
    saving: false,
    open: {},              // раскрытые строки с разбивкой по изделиям
    onlyToBuy: false,
    _timer: null,

    init() {
      this.calc();
      this.$watch('date', () => { history.replaceState(null, '', `?date=${this.date}`); this.calc(); });
      this.$watch('safety', () => this.calcSoon());
    },

    calcSoon() { clearTimeout(this._timer); this._timer = setTimeout(() => this.calc(), 300); },

    async calc() {
      const s = Number(this.safety);
      if (!(s >= 0 && s <= 50)) return toast.warning('Страховой запас — от 0 до 50%');
      this.loading = !this.result;
      try {
        this.result = await api.post('/api/admin/procurement', { date: this.date, safety_percent: s, stock: this.stock });
      } catch (e) { toast.error(e.message); } finally { this.loading = false; }
    },

    setStock(r, value) {
      const v = Number(String(value).replace(',', '.'));
      if (!Number.isFinite(v) || v < 0) { toast.error('Остаток — неотрицательное число'); return; }
      this.stock = { ...this.stock, [r.ingredient_id]: v };
      this.calcSoon();
    },
    get dirtyStock() { return Object.keys(this.stock).length > 0; },

    /** Сохранить введённые остатки в справочник сырья (после инвентаризации склада). */
    async saveStock() {
      this.saving = true;
      try {
        const items = Object.entries(this.stock).map(([id, q]) => ({ id: Number(id), stock_qty: q }));
        const r = await api.put('/api/admin/ingredients-stock', { items });
        toast.success(`Остатки сохранены на складе: ${r.updated} поз.`);
        this.stock = {};
        await this.calc();
      } catch (e) { toast.error(e.message); } finally { this.saving = false; }
    },
    resetStock() { this.stock = {}; this.calc(); toast.info('Остатки взяты из справочника сырья'); },

    get rows() {
      if (!this.result) return [];
      return this.onlyToBuy ? this.result.rows.filter((r) => !r.enough) : this.result.rows;
    },

    // ---------- экспорт ----------
    exportUrl(ext) { return `/admin/export/procurement.${ext}?date=${this.date}&safety=${Number(this.safety) || 0}`; },
    /** В документ попадают остатки из справочника — несохранённые ручные остатки предупреждаем. */
    warnUnsaved() {
      if (this.dirtyStock) toast.warning('В документе — остатки из справочника. Сохраните введённые остатки на склад, чтобы учесть их', 7000);
      else toast.info('Документ формируется…', 2500);
    },

    // ---------- форматирование ----------
    money: (v, d = 0) => fmt.money(v, d),
    q(v, unit) {
      // кг и л — до 3 знаков (граммы), штуки — целые
      return unit === 'pcs' ? fmt.number(v, 0) : fmt.number(v, 3).replace(/,?0+$/, '') || '0';
    },
    small(v, unit) { return `${fmt.number(v, unit === 'pcs' ? 1 : 0)} ${unit === 'kg' ? 'г' : unit === 'l' ? 'мл' : 'шт'}`; },
  }));
});
