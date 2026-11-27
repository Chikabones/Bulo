/**
 * Производственный план (админ): сводка по позициям, матрица «выпечка × кофейни»,
 * список заказов со статусами, массовая смена статусов и закрытие смены.
 */
document.addEventListener('alpine:init', () => {
  const NEXT = { accepted: 'in_production', in_production: 'ready', ready: 'delivered' };
  const LABEL = { accepted: 'Принят', in_production: 'Готовится', ready: 'Готов', delivered: 'Доставлен', cancelled: 'Отменён' };

  /** Компонент выбора даты (общий для производства и закупки). */
  window.dateChips = (today) => {
    const iso = (d) => d.toISOString().slice(0, 10);
    const base = new Date(`${today}T00:00:00Z`);
    const add = (n) => { const d = new Date(base); d.setUTCDate(d.getUTCDate() + n); return iso(d); };
    return [
      { label: 'Сегодня', value: add(0) },
      { label: 'Завтра', value: add(1) },
      { label: 'Послезавтра', value: add(2) },
    ];
  };

  Alpine.data('productionPlan', (opts) => ({
    date: opts.date,
    chips: dateChips(opts.today),
    tab: 'summary',          // summary | networks | matrix | status | orders
    loading: true,
    plan: null,
    status: null,            // статус точек на дату (кто отправил заказ)
    statusFilter: '',
    mgmt: !!opts.mgmt,       // руководство может ставить «Доставлен» и закрывать смену
    busy: false,
    confirm: null,           // { to_status, title, text, count }

    init() {
      this.load();
      this.$watch('date', () => { this.syncUrl(); this.load(); });
    },
    syncUrl() { history.replaceState(null, '', `?date=${this.date}`); },

    async load() {
      this.loading = true;
      try {
        [this.plan, this.status] = await Promise.all([
          api.get(`/api/admin/production?date=${this.date}`),
          api.get(`/api/admin/branch-status?date=${this.date}`),
        ]);
      } catch (e) { toast.error(e.message); }
      finally { this.loading = false; }
    },

    // ---------- вспомогательные ----------
    get t() { return this.plan ? this.plan.totals : { orders: 0, branches: 0, networks: 0, pieces: 0, amount: 0, weight_kg: 0 }; },
    get closed() { return this.plan && this.plan.shift.closed; },
    count(status) { return this.plan ? this.plan.status_counts[status] || 0 : 0; },
    /** Сколько заказов сдвинет массовая операция (стоят раньше целевого статуса). */
    movable(to) {
      const order = ['accepted', 'in_production', 'ready', 'delivered'];
      const idx = order.indexOf(to);
      return order.slice(0, idx).reduce((s, st) => s + this.count(st), 0);
    },
    progress(status) { return this.t.orders ? (this.count(status) / this.t.orders) * 100 : 0; },
    maxQty() { return this.plan ? Math.max(1, ...this.plan.summary.map((r) => r.qty)) : 1; },
    deadlineText() {
      if (!this.plan) return '';
      const d = new Date(this.plan.deadline);
      return d.toLocaleString('ru-RU', { timeZone: 'Asia/Bishkek', day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit' });
    },

    // ---------- массовые операции ----------
    ask(to) {
      const n = this.movable(to);
      if (!n) return toast.info(`Нет заказов, которые можно перевести в «${LABEL[to]}»`);
      const warn = to === 'in_production' && this.plan.intake_open
        ? ' Приём заказов ещё открыт: после перевода в «Готовится» кофейни не смогут изменить эти заказы.' : '';
      this.confirm = {
        to_status: to, count: n,
        title: `Перевести ${n} ${this.plural(n, ['заказ', 'заказа', 'заказов'])} в «${LABEL[to]}»?`,
        text: `Статус сменится у всех заказов на ${this.plan.date_human}, которые ещё не дошли до этого этапа.${warn}`,
      };
    },
    async bulk() {
      this.busy = true;
      try {
        const r = await api.post('/api/admin/production/status', { date: this.date, to_status: this.confirm.to_status });
        toast.success(`«${r.status_label}»: переведено ${r.moved}` + (r.skipped ? `, пропущено ${r.skipped}` : ''));
        this.confirm = null;
        await this.load();
      } catch (e) { toast.error(e.message); } finally { this.busy = false; }
    },
    async advance(o) {
      const to = NEXT[o.status];
      if (!to) return;
      try {
        await api.post(`/api/admin/orders/${o.id}/status`, { to_status: to });
        toast.success(`${o.number} → «${LABEL[to]}»`);
        await this.load();
      } catch (e) { toast.error(e.message); }
    },
    /** Следующий статус для кнопки: цех доводит до «Готов», доставку отмечает руководство. */
    nextLabel(o) {
      const next = NEXT[o.status];
      if (!next || (next === 'delivered' && !this.mgmt)) return null;
      return LABEL[next];
    },
    get statusRows() {
      if (!this.status) return [];
      return this.statusFilter ? this.status.rows.filter((r) => r.state === this.statusFilter) : this.status.rows;
    },
    phoneFmt(v) {
      const d = (v || '').replace(/\D/g, '');
      return d.length === 12 ? `+996 ${d.slice(3, 6)} ${d.slice(6, 9)} ${d.slice(9)}` : v;
    },

    async toggleShift() {
      this.busy = true;
      try {
        const r = await api.post('/api/admin/production/shift', { date: this.date, closed: !this.closed });
        r.closed ? toast.success(`Смена на ${this.plan.date_human} закрыта`) : toast.info('Смена снова открыта');
        await this.load();
      } catch (e) { toast.error(e.message, 8000); } finally { this.busy = false; }
    },

    // ---------- вид ----------
    money: (v) => fmt.money(v),
    num: (v) => fmt.number(v),
    kg: (v) => `${fmt.number(v, 1)} кг`,
    art: (r) => bakeryArt(r.category_slug, r.color),
    plural(n, f) { const a = n % 100, b = n % 10; if (a > 10 && a < 20) return f[2]; if (b === 1) return f[0]; if (b >= 2 && b <= 4) return f[1]; return f[2]; },
    print() { window.print(); },
  }));
});
