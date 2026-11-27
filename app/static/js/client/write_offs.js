/**
 * Вкладка «Списания»: быстрая отправка списаний за смену.
 *  1) выбрать дату смены (сегодня или до 3 дней назад, чтобы дослать забытое);
 *  2) отметить позиции и количество кнопками + / −;
 *  3) в «шторке» указать причину для каждой строки (по умолчанию «Не продано за смену»)
 *     и при необходимости комментарий — и отправить.
 * Ниже — отправленные за неделю списания; ошибочную строку можно удалить в тот же день.
 */
document.addEventListener('alpine:init', () => {
  Alpine.data('writeOffs', (opts) => ({
    loading: true,
    products: [],
    reasons: [],
    search: '',
    day: opts.today,
    lines: {},            // product_id → { qty, reason, comment }
    defaultReason: 'unsold',
    sheetOpen: false,
    sending: false,
    history: [],
    backdate: 3,

    get branchId() { return Alpine.store('branch').id; },
    get branch() { return Alpine.store('branch').current; },

    async init() {
      try {
        const [cat, ctx] = await Promise.all([api.get('/api/app/catalog'), api.get('/api/app/context')]);
        this.products = cat.products;
        this.reasons = ctx.reasons;
      } catch (e) { toast.error(e.message); }
      await this.loadHistory();
      this.loading = false;
      window.addEventListener('branch-changed', () => { this.lines = {}; this.loadHistory(); });
    },

    // ---------- даты смены ----------
    shift(days) {
      const d = new Date(`${opts.today}T00:00:00Z`);
      d.setUTCDate(d.getUTCDate() - days);
      return d.toISOString().slice(0, 10);
    },
    get days() {
      const labels = ['Сегодня', 'Вчера', 'Позавчера'];
      return Array.from({ length: this.backdate + 1 }, (_, i) => {
        const iso = this.shift(i);
        const d = new Date(`${iso}T00:00:00`);
        return { iso, label: labels[i] || d.toLocaleDateString('ru-RU', { weekday: 'short' }),
                 human: d.toLocaleDateString('ru-RU', { day: 'numeric', month: 'short' }).replace('.', '') };
      });
    },

    // ---------- выбор позиций ----------
    get filtered() {
      const q = this.search.trim().toLowerCase();
      return this.products.filter((p) => !q || p.name.toLowerCase().includes(q));
    },
    qty(p) { return this.lines[p.id] ? this.lines[p.id].qty : 0; },
    inc(p) {
      const cur = this.lines[p.id];
      this.lines = { ...this.lines, [p.id]: cur ? { ...cur, qty: Math.min(cur.qty + 1, 500) }
                                              : { qty: 1, reason: this.defaultReason, comment: '' } };
    },
    dec(p) {
      const cur = this.lines[p.id];
      if (!cur) return;
      const next = { ...this.lines };
      if (cur.qty <= 1) delete next[p.id]; else next[p.id] = { ...cur, qty: cur.qty - 1 };
      this.lines = next;
    },
    get list() {
      return this.products.filter((p) => this.lines[p.id]).map((p) => ({ p, ...this.lines[p.id] }));
    },
    get totalQty() { return this.list.reduce((s, l) => s + l.qty, 0); },
    setReason(pid, reason) { this.lines = { ...this.lines, [pid]: { ...this.lines[pid], reason } }; },
    setComment(pid, comment) { this.lines[pid].comment = comment; },
    reasonLabel(v) { const r = this.reasons.find((x) => x.value === v); return r ? r.label : v; },

    // ---------- отправка ----------
    async send() {
      if (!this.list.length) return toast.warning('Отметьте хотя бы одну позицию');
      if (this.branch && !this.branch.is_active) return toast.error('Филиал отключён — списания не принимаются');
      this.sending = true;
      try {
        const r = await api.post('/api/app/write-offs', {
          write_off_date: this.day,
          branch_id: this.branchId,
          items: this.list.map((l) => ({ product_id: l.p.id, quantity: l.qty, reason: l.reason, comment: l.comment || null })),
        });
        toast.success(`Списание отправлено: ${r.created} поз., ${r.quantity} шт`);
        this.lines = {};
        this.sheetOpen = false;
        await this.loadHistory();
      } catch (e) { toast.error(e.message); } finally { this.sending = false; }
    },

    // ---------- отправленные ----------
    async loadHistory() {
      if (!this.branchId) return;
      try {
        const r = await api.get(`/api/app/write-offs?branch_id=${this.branchId}&date_from=${this.shift(6)}&date_to=${opts.today}`);
        this.history = r.items;
        this.backdate = r.backdate_days;
      } catch (e) { toast.error(e.message); }
    },
    get historyByDay() {
      const groups = {};
      for (const w of this.history) (groups[w.date] = groups[w.date] || { date: w.date, human: w.date_human, items: [], qty: 0 }).items.push(w);
      return Object.values(groups).map((g) => ({ ...g, qty: g.items.reduce((s, w) => s + w.quantity, 0) }));
    },
    async remove(w) {
      try {
        await api.del(`/api/app/write-offs/${w.id}`);
        toast.success('Строка списания удалена');
        await this.loadHistory();
      } catch (e) { toast.error(e.message); }
    },
    art: (p) => bakeryArt(p.category_slug, p.color),
  }));
});
