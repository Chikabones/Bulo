/**
 * Вкладка «Заказ» кабинета кофейни.
 *
 *  - филиал берётся из Alpine.store('branch') (управляющий переключает его в шапке);
 *  - по умолчанию выбрана ближайшая открытая дата (обычно завтра), кнопками — 7 дней,
 *    любая другая дата вперёд — через календарь;
 *  - если на дату у филиала уже есть заказ «Принят» и дедлайн не прошёл — он открывается
 *    на редактирование («Обновить заказ»), иначе показывается только для просмотра;
 *  - черновик нового заказа хранится в браузере отдельно для каждого филиала и даты.
 *
 * Все правила (дедлайн, кратность, стоп-лист, доступ к филиалу) дублируются на сервере.
 */
document.addEventListener('alpine:init', () => {
  Alpine.data('orderBuilder', (opts) => ({
    loading: true,
    categories: [],
    products: [],
    dates: [],
    horizon: 60,
    selectedDate: null,
    activeCat: 'all',
    search: '',
    cart: {},
    comment: '',
    editingOrder: null,
    lockedOrder: null,
    submitting: false,
    cartOpen: false,
    cancelOpen: false,
    nowTs: Date.now(),
    loadedAt: Date.now(),
    pickDate: '',          // значение календаря «Другая дата»

    get branchId() { return Alpine.store('branch').id; },
    get branch() { return Alpine.store('branch').current; },

    async init() {
      if (opts.initialBranch) Alpine.store('branch').set(opts.initialBranch);
      try {
        const cat = await api.get('/api/app/catalog');
        this.categories = cat.categories;
        this.products = cat.products;
      } catch (e) { toast.error(e.message); }
      await this.loadDates(opts.initialDate);
      this.loading = false;

      if (opts.fromOrder) this.repeatLast(opts.fromOrder);
      else if (opts.repeat) this.repeatLast();

      setInterval(() => { this.nowTs = Date.now(); this.checkDeadlineCrossed(); }, 1000);
      this.$watch('cart', () => this.saveDraft());
      this.$watch('comment', () => this.saveDraft());
      // Управляющий переключил филиал в шапке — перечитываем даты и заказы для новой точки
      window.addEventListener('branch-changed', () => this.loadDates(this.selectedDate));
    },

    /** Загружает даты для текущего филиала и выбирает нужную (или ближайшую открытую). */
    async loadDates(wanted) {
      if (!this.branchId) { toast.warning('Нет активного филиала — обратитесь к управляющему сети'); return; }
      try {
        const q = new URLSearchParams({ branch_id: this.branchId });
        if (wanted) q.set('extra', wanted);
        const dd = await api.get(`/api/app/delivery-dates?${q}`);
        this.dates = dd.dates;
        this.horizon = dd.horizon_days;
        this.loadedAt = Date.now();
        this.nowTs = Date.now();
        const target = this.dates.find((d) => d.date === wanted) || this.dates.find((d) => d.open) || this.dates[0];
        await this.applyDate(target, { silent: true });
      } catch (e) { toast.error(e.message); }
    },

    // ---------- даты и дедлайн ----------
    get current() { return this.dates.find((d) => d.date === this.selectedDate) || null; },
    get quickDates() { return this.dates.slice(0, 7); },
    get extraDate() { return this.dates.length > 7 ? this.dates.find((d, i) => i >= 7) : null; },
    get minDate() { return this.dates[0] ? this.dates[0].date : ''; },
    get maxDate() {
      if (!this.dates[0]) return '';
      const d = new Date(`${this.dates[0].date}T00:00:00Z`);
      d.setUTCDate(d.getUTCDate() + this.horizon - 1);
      return d.toISOString().slice(0, 10);
    },
    get secondsLeft() {
      if (!this.current) return 0;
      return Math.max(0, Math.round(this.current.seconds_left - (this.nowTs - this.loadedAt) / 1000));
    },
    get isOpen() { return this.secondsLeft > 0; },
    get urgent() { return this.isOpen && this.secondsLeft < 3600; },
    get countdown() {
      const s = this.secondsLeft;
      if (s > 86400) {
        const days = Math.floor(s / 86400);
        return `${days} ${fmt.plural(days, ['день', 'дня', 'дней'])} ${fmt.countdown(s % 86400).slice(0, 5)}`;
      }
      return fmt.countdown(s);
    },

    checkDeadlineCrossed() {
      if (this.current && this.current.open && this.secondsLeft === 0) {
        this.current.open = false;
        if (this.editingOrder) { this.lockedOrder = { ...this.editingOrder, editable: false }; this.editingOrder = null; }
        toast.warning(`Приём заказов на ${this.current.human} закрыт в 22:00. Выберите следующую дату`, 8000);
      }
    },

    selectDate(d) {
      if (d.date === this.selectedDate) return;
      if (!d.open && !d.order) {
        toast.warning(`Приём на ${d.human} закрыт в 22:00. Выберите другую дату`);
        return;
      }
      this.applyDate(d);
    },

    /** Выбор любой даты в календаре: сервер вернёт информацию и по ней. */
    async calendarPick() {
      if (!this.pickDate) return;
      if (this.pickDate < this.minDate || this.pickDate > this.maxDate) {
        toast.warning(`Можно выбрать дату с завтрашнего дня и не дальше чем на ${this.horizon} дней`);
        return;
      }
      await this.loadDates(this.pickDate);
    },

    async applyDate(d, { silent = false } = {}) {
      if (!d) return;
      this.selectedDate = d.date;
      this.editingOrder = null;
      this.lockedOrder = null;
      this.cart = {};
      this.comment = '';
      if (d.order) {
        try {
          const order = await api.get(`/api/app/orders/${d.order.id}`);
          this.cart = Object.fromEntries(order.items.map((i) => [i.product_id, i.quantity]));
          this.comment = order.comment;
          if (order.editable) {
            this.editingOrder = order;
            if (!silent) toast.info(`На ${d.human} уже есть заказ ${order.number} — его можно обновить до 22:00`);
          } else {
            this.lockedOrder = order;
          }
        } catch (e) { toast.error(e.message); }
        return;
      }
      this.loadDraft();
    },

    // ---------- черновик (по филиалу и дате) ----------
    get draftKey() { return `bulo_draft_${this.branchId}_${this.selectedDate}`; },
    saveDraft() {
      if (!this.selectedDate || this.editingOrder || this.lockedOrder) return;
      const empty = !Object.keys(this.cart).length && !this.comment;
      if (empty) localStorage.removeItem(this.draftKey);
      else localStorage.setItem(this.draftKey, JSON.stringify({ cart: this.cart, comment: this.comment }));
    },
    loadDraft() {
      try {
        const raw = JSON.parse(localStorage.getItem(this.draftKey) || 'null');
        if (!raw) return;
        const ids = new Set(this.products.map((p) => p.id));
        this.cart = Object.fromEntries(Object.entries(raw.cart || {}).filter(([id]) => ids.has(Number(id))));
        this.comment = raw.comment || '';
      } catch { /* повреждённый черновик игнорируем */ }
    },

    // ---------- каталог ----------
    get filteredProducts() {
      const q = this.search.trim().toLowerCase();
      return this.products.filter((p) =>
        (this.activeCat === 'all' || p.category_id === this.activeCat) &&
        (!q || p.name.toLowerCase().includes(q) || p.description.toLowerCase().includes(q)));
    },
    countIn(catId) { return this.products.filter((p) => p.category_id === catId && this.cart[p.id]).length; },

    // ---------- количество ----------
    qty(p) { return this.cart[p.id] || 0; },
    get canEdit() { return !this.lockedOrder && this.isOpen && !!(this.branch && this.branch.is_active); },
    inc(p) {
      if (!this.canEdit) return this.explainLocked();
      const cur = this.qty(p);
      this.setQty(p, cur === 0 ? Math.max(p.min_qty, p.order_step) : cur + p.order_step);
    },
    dec(p) {
      const next = this.qty(p) - p.order_step;
      this.setQty(p, next < p.min_qty ? 0 : next);
    },
    typed(p, value) {
      let n = parseInt(value, 10);
      if (!Number.isFinite(n) || n <= 0) return this.setQty(p, 0);
      n = Math.ceil(n / p.order_step) * p.order_step;
      n = Math.max(n, Math.ceil(p.min_qty / p.order_step) * p.order_step);
      this.setQty(p, Math.min(n, 1000));
    },
    setQty(p, n) {
      const next = { ...this.cart };
      if (n > 0) next[p.id] = n; else delete next[p.id];
      this.cart = next;
    },
    explainLocked() {
      if (this.lockedOrder) toast.warning(`Заказ ${this.lockedOrder.number} уже нельзя изменить`);
      else toast.warning('Приём заказов на эту дату закрыт');
    },

    // ---------- корзина ----------
    get lines() {
      return this.products.filter((p) => this.cart[p.id])
        .map((p) => ({ p, qty: this.cart[p.id], sum: this.cart[p.id] * p.price }));
    },
    get totalItems() { return this.lines.reduce((s, l) => s + l.qty, 0); },
    get totalAmount() { return this.lines.reduce((s, l) => s + l.sum, 0); },
    get hasChanges() {
      if (!this.editingOrder) return this.lines.length > 0;
      const orig = Object.fromEntries(this.editingOrder.items.map((i) => [i.product_id, i.quantity]));
      const same = JSON.stringify(Object.entries(orig).sort()) === JSON.stringify(Object.entries(this.cart).sort());
      return !same || (this.comment || '') !== (this.editingOrder.comment || '');
    },
    clearCart() { this.cart = {}; },

    async repeatLast(orderId = null) {
      if (!this.canEdit) return this.explainLocked();
      try {
        const last = await api.get(orderId ? `/api/app/orders/${orderId}` : `/api/app/orders/last?branch_id=${this.branchId}`);
        const byId = Object.fromEntries(this.products.map((p) => [p.id, p]));
        const next = {};
        const skipped = [];
        for (const item of last.items) {
          const p = byId[item.product_id];
          if (!p) { skipped.push(item.name); continue; }
          next[p.id] = Math.max(Math.ceil(item.quantity / p.order_step) * p.order_step, p.min_qty);
        }
        this.cart = next;
        toast.success(`Корзина заполнена по заказу ${last.number}: ${Object.keys(next).length} поз.`);
        if (skipped.length) toast.warning(`Сейчас недоступно: ${skipped.join(', ')}`, 7000);
      } catch (e) { toast.error(e.message); }
    },

    // ---------- отправка ----------
    payload() {
      return { comment: this.comment, items: this.lines.map((l) => ({ product_id: l.p.id, quantity: l.qty })) };
    },
    async submit() {
      if (!this.lines.length) return toast.warning('Корзина пуста — добавьте выпечку');
      if (!this.isOpen) return this.explainLocked();
      this.submitting = true;
      try {
        let order;
        if (this.editingOrder) {
          order = await api.put(`/api/app/orders/${this.editingOrder.id}`, this.payload());
        } else {
          order = await api.post('/api/app/orders', { ...this.payload(), delivery_date: this.selectedDate, branch_id: this.branchId });
          localStorage.removeItem(this.draftKey);
        }
        const verb = this.editingOrder ? 'обновлён' : 'отправлен в цех';
        window.location.href = `/app/orders?toast=${encodeURIComponent(`Заказ ${order.number} ${verb}`)}`;
      } catch (e) {
        toast.error(e.message);
        this.submitting = false;
        // Заказ на эту дату уже есть (например, отправлен с другого телефона) — открываем его
        // на редактирование вместо второго заказа: дублей на одну дату не бывает.
        if (e.status === 409 && !this.editingOrder) await this.loadDates(this.selectedDate);
      }
    },
    async cancelOrder() {
      this.submitting = true;
      try {
        const order = await api.post(`/api/app/orders/${this.editingOrder.id}/cancel`, {});
        this.cancelOpen = false;
        this.cartOpen = false;
        toast.success(`Заказ ${order.number} отменён`);
        await this.loadDates(this.selectedDate);
      } catch (e) { toast.error(e.message); } finally { this.submitting = false; }
    },

    // ---------- оформление ----------
    money: (v) => fmt.money(v),
    stepHint(p) { return p.order_step === 1 ? `от ${p.min_qty} шт` : `кратно ${p.order_step} шт · от ${p.min_qty}`; },
    art(p) { return bakeryArt(p.category_slug, p.color); },
  }));

  /**
   * Полоса «Заказ на завтра» для управляющего сети: какие точки уже отправили заказ.
   * Клик по точке переключает филиал (дата остаётся выбранной в конструкторе).
   */
  Alpine.data('tomorrowStrip', () => ({
    data: null,
    async init() {
      if (!Alpine.store('branch').isManager) return;
      try { this.data = await api.get('/api/app/tomorrow'); } catch (e) { /* полоса необязательна */ }
    },
    pick(b) { Alpine.store('branch').set(b.branch_id); },
  }));
});
