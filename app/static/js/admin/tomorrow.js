/**
 * «Заказы на завтра» (цех и руководство): все точки по сетям, кто отправил заказ,
 * статусы, сводка по позициям и лента событий. Обновляется раз в минуту.
 *
 * Суммы приходят с сервера только руководству; цех видит штуки и ставит «Готовится» / «Готов».
 */
document.addEventListener('alpine:init', () => {
  const NEXT = { accepted: 'in_production', in_production: 'ready', ready: 'delivered' };
  const LABEL = { accepted: 'Принят', in_production: 'Готовится', ready: 'Готов', delivered: 'Доставлен', cancelled: 'Отменён' };
  const STATE = { sent: 'Отправлен', waiting: 'Ждём заказ', overdue: 'Не отправлен' };

  Alpine.data('tomorrowBoard', (opts) => ({
    date: opts.date,
    data: null,
    loading: true,
    busy: false,
    filter: '',            // '' | sent | waiting | overdue
    open: {},              // раскрытые составы заказов: { branch_id: true }
    nowTs: Date.now(),
    loadedAt: Date.now(),

    init() {
      this.load();
      this.$watch('date', () => { history.replaceState(null, '', `?date=${this.date}`); this.load(); });
      setInterval(() => { this.nowTs = Date.now(); }, 1000);
      setInterval(() => { if (!document.hidden && !this.busy) this.load(true); }, 60000);
    },

    async load(quiet = false) {
      if (!quiet) this.loading = true;
      try {
        this.data = await api.get(`/api/admin/tomorrow?date=${this.date}`);
        this.loadedAt = Date.now();
        this.nowTs = Date.now();
      } catch (e) { if (!quiet) toast.error(e.message); }
      finally { this.loading = false; }
    },

    get s() { return this.data ? this.data.summary : { branches_total: 0, sent: 0, waiting: 0, overdue: 0, pieces: 0, networks: 0, status_counts: {} }; },
    get money() { return this.data && this.data.can.see_money; },
    get secondsLeft() {
      if (!this.data) return 0;
      return Math.max(0, Math.round(this.data.seconds_left - (this.nowTs - this.loadedAt) / 1000));
    },
    get networks() {
      if (!this.data) return [];
      if (!this.filter) return this.data.networks;
      return this.data.networks
        .map((n) => ({ ...n, branches: n.branches.filter((b) => b.state === this.filter) }))
        .filter((n) => n.branches.length);
    },
    get maxQty() { return this.data ? Math.max(1, ...this.data.products.map((p) => p.qty)) : 1; },
    count(st) { return this.data ? this.data.summary.status_counts[st] || 0 : 0; },
    stateLabel: (st) => STATE[st] || st,
    deadlineText() {
      if (!this.data) return '';
      return new Date(this.data.deadline).toLocaleString('ru-RU', { timeZone: 'Asia/Bishkek', day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit' });
    },
    timeText(iso) {
      return iso ? new Date(iso).toLocaleString('ru-RU', { timeZone: 'Asia/Bishkek', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : '';
    },

    /** Следующий статус для кнопки: цех — до «Готов», «Доставлен» — только руководство. */
    nextLabel(o) {
      const next = NEXT[o.status];
      return next && this.data.can.statuses.includes(next) ? LABEL[next] : null;
    },
    async advance(o) {
      const to = NEXT[o.status];
      if (!to) return;
      this.busy = true;
      try {
        await api.post(`/api/admin/orders/${o.id}/status`, { to_status: to });
        toast.success(`${o.number} → «${LABEL[to]}»`);
        await this.load(true);
      } catch (e) { toast.error(e.message); } finally { this.busy = false; }
    },
    async bulk(to) {
      const n = to === 'in_production' ? this.count('accepted') : this.count('accepted') + this.count('in_production');
      if (!n) return toast.info(`Нет заказов, которые можно перевести в «${LABEL[to]}»`);
      if (to === 'in_production' && this.data.intake_open
          && !confirm(`Приём заказов ещё открыт. После перевода в «Готовится» кофейни не смогут изменить ${n} заказ(ов). Продолжить?`)) return;
      this.busy = true;
      try {
        const r = await api.post('/api/admin/production/status', { date: this.date, to_status: to });
        toast.success(`«${r.status_label}»: переведено ${r.moved}` + (r.skipped ? `, пропущено ${r.skipped}` : ''));
        await this.load(true);
      } catch (e) { toast.error(e.message); } finally { this.busy = false; }
    },

    fmtMoney: (v) => fmt.money(v),
    num: (v) => fmt.number(v),
    countdown() { return fmt.countdown(this.secondsLeft); },
  }));
});
