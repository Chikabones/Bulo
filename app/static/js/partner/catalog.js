/**
 * Каталог и оформление ночного заказа (кабинет партнёра).
 *
 * Состояние страницы:
 *  - dates          — даты доставки с дедлайнами и уже существующими заказами (с сервера);
 *  - selectedDate   — выбранная дата доставки;
 *  - cart           — корзина { product_id: количество };
 *  - editingOrder   — заказ, который редактируем (если на дату уже есть «Принят» до дедлайна);
 *  - lockedOrder    — заказ, который уже нельзя менять (в цехе / дедлайн прошёл).
 * Черновик корзины для НОВОГО заказа сохраняется в localStorage — бариста может
 * закрыть телефон и вернуться к заказу позже.
 *
 * Все правила (дедлайн, кратность, стоп-лист) дублируются на сервере — фронтенд лишь подсказывает.
 */
document.addEventListener('alpine:init', () => {
  Alpine.data('orderBuilder', (opts) => ({
    // ---------- данные ----------
    loading: true,
    categories: [],
    products: [],
    dates: [],
    selectedDate: null,
    activeCat: 'all',
    search: '',
    cart: {},
    comment: '',
    editingOrder: null,
    lockedOrder: null,
    submitting: false,
    cartOpen: false,      // «шторка» корзины на телефоне
    cancelOpen: false,    // модальное окно отмены
    nowTs: Date.now(),
    loadedAt: Date.now(),

    async init() {
      try {
        const [cat, dd] = await Promise.all([api.get('/api/partner/catalog'), api.get('/api/partner/delivery-dates')]);
        this.categories = cat.categories;
        this.products = cat.products;
        this.dates = dd.dates;
        this.loadedAt = Date.now();
      } catch (e) {
        toast.error(e.message);
        return;
      } finally {
        this.loading = false;
      }

      // Дата: из ссылки (?date=) или ближайшая открытая
      const fromUrl = this.dates.find((d) => d.date === opts.initialDate);
      const firstOpen = this.dates.find((d) => d.open);
      await this.applyDate(fromUrl || firstOpen || this.dates[0], { silent: true });

      if (opts.fromOrder) this.repeatLast(opts.fromOrder);
      else if (opts.repeat) this.repeatLast();

      // Тикаем раз в секунду для таймера дедлайна
      setInterval(() => { this.nowTs = Date.now(); this.checkDeadlineCrossed(); }, 1000);

      // Черновик корзины — сохраняем при каждом изменении (только для нового заказа)
      this.$watch('cart', () => this.saveDraft());
      this.$watch('comment', () => this.saveDraft());
    },

    // ---------- даты и дедлайн ----------
    get current() { return this.dates.find((d) => d.date === this.selectedDate) || null; },

    /** Секунды до дедлайна выбранной даты (считаем от момента загрузки, по серверным данным). */
    get secondsLeft() {
      if (!this.current) return 0;
      return Math.max(0, Math.round(this.current.seconds_left - (this.nowTs - this.loadedAt) / 1000));
    },
    get isOpen() { return this.secondsLeft > 0; },
    get urgent() { return this.isOpen && this.secondsLeft < 3600; },
    get countdown() { return fmt.countdown(this.secondsLeft); },

    /** Если дедлайн наступил, пока страница открыта, — блокируем оформление и предупреждаем. */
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
        toast.warning(`Приём на ${d.human} закрыт в 22:00. Доступна следующая дата`);
        return;
      }
      this.applyDate(d);
    },

    async applyDate(d, { silent = false } = {}) {
      this.selectedDate = d.date;
      this.editingOrder = null;
      this.lockedOrder = null;
      this.cart = {};
      this.comment = '';

      if (d.order) {
        // На эту дату заказ уже есть: редактируем или показываем, что он заблокирован
        try {
          const order = await api.get(`/api/partner/orders/${d.order.id}`);
          if (order.editable) {
            this.editingOrder = order;
            this.cart = Object.fromEntries(order.items.map((i) => [i.product_id, i.quantity]));
            this.comment = order.comment;
            if (!silent) toast.info(`На ${d.human} уже есть заказ ${order.number} — можно изменить его до 22:00`);
          } else {
            // Показываем состав (только для просмотра — кнопки количества заблокированы)
            this.lockedOrder = order;
            this.cart = Object.fromEntries(order.items.map((i) => [i.product_id, i.quantity]));
            this.comment = order.comment;
          }
        } catch (e) { toast.error(e.message); }
        return;
      }
      this.loadDraft();
    },

    // ---------- черновик ----------
    get draftKey() { return `bulo_draft_${opts.partnerId}_${this.selectedDate}`; },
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
        // Оставляем только позиции, которые всё ещё есть в каталоге
        const ids = new Set(this.products.map((p) => p.id));
        this.cart = Object.fromEntries(Object.entries(raw.cart || {}).filter(([id]) => ids.has(Number(id))));
        this.comment = raw.comment || '';
      } catch { /* повреждённый черновик просто игнорируем */ }
    },

    // ---------- каталог ----------
    get filteredProducts() {
      const q = this.search.trim().toLowerCase();
      return this.products.filter((p) =>
        (this.activeCat === 'all' || p.category_id === this.activeCat) &&
        (!q || p.name.toLowerCase().includes(q) || p.description.toLowerCase().includes(q)));
    },
    countIn(catId) {
      return this.products.filter((p) => p.category_id === catId && this.cart[p.id]).length;
    },

    // ---------- количество (с учётом минимальной партии и кратности) ----------
    qty(p) { return this.cart[p.id] || 0; },
    get canEdit() { return !this.lockedOrder && this.isOpen; },

    inc(p) {
      if (!this.canEdit) return this.explainLocked();
      const cur = this.qty(p);
      this.setQty(p, cur === 0 ? Math.max(p.min_qty, p.order_step) : cur + p.order_step);
    },
    dec(p) {
      const cur = this.qty(p);
      const next = cur - p.order_step;
      this.setQty(p, next < p.min_qty ? 0 : next);
    },
    /** Ручной ввод: округляем вверх до кратного шагу и не меньше минимальной партии. */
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
      return this.products
        .filter((p) => this.cart[p.id])
        .map((p) => ({ p, qty: this.cart[p.id], sum: this.cart[p.id] * p.price }));
    },
    get totalItems() { return this.lines.reduce((s, l) => s + l.qty, 0); },
    get totalAmount() { return this.lines.reduce((s, l) => s + l.sum, 0); },
    get hasChanges() {
      if (!this.editingOrder) return this.lines.length > 0;
      const orig = Object.fromEntries(this.editingOrder.items.map((i) => [i.product_id, i.quantity]));
      const sameItems = JSON.stringify(Object.entries(orig).sort()) === JSON.stringify(Object.entries(this.cart).map(([k, v]) => [k, v]).sort());
      return !sameItems || (this.comment || '') !== (this.editingOrder.comment || '');
    },
    clearCart() { this.cart = {}; },

    /** Заполняет корзину составом прошлого заказа (последнего или конкретного по id). */
    async repeatLast(orderId = null) {
      if (!this.canEdit) return this.explainLocked();
      try {
        const last = await api.get(orderId ? `/api/partner/orders/${orderId}` : '/api/partner/orders/last');
        const byId = Object.fromEntries(this.products.map((p) => [p.id, p]));
        const next = {};
        const skipped = [];
        for (const item of last.items) {
          const p = byId[item.product_id];
          if (!p || item.available === false) { skipped.push(item.name); continue; }
          let q = Math.ceil(item.quantity / p.order_step) * p.order_step;
          next[p.id] = Math.max(q, p.min_qty);
        }
        this.cart = next;
        const n = Object.keys(next).length;
        toast.success(`Корзина заполнена по заказу ${last.number}: ${n} поз.`);
        if (skipped.length) toast.warning(`Недоступно сейчас: ${skipped.join(', ')}`, 7000);
      } catch (e) { toast.error(e.message); }
    },

    // ---------- отправка ----------
    payload() {
      return {
        comment: this.comment,
        items: this.lines.map((l) => ({ product_id: l.p.id, quantity: l.qty })),
      };
    },

    async submit() {
      if (!this.lines.length) return toast.warning('Корзина пуста — добавьте выпечку');
      if (!this.isOpen) return this.explainLocked();
      this.submitting = true;
      try {
        let order;
        if (this.editingOrder) {
          order = await api.put(`/api/partner/orders/${this.editingOrder.id}`, this.payload());
        } else {
          order = await api.post('/api/partner/orders', { ...this.payload(), delivery_date: this.selectedDate });
          localStorage.removeItem(this.draftKey);
        }
        const verb = this.editingOrder ? 'изменён' : 'принят';
        window.location.href = `/partner?toast=${encodeURIComponent(`Заказ ${order.number} ${verb} · ${fmt.money(order.total_amount)}`)}`;
      } catch (e) {
        toast.error(e.message);
        this.submitting = false;
      }
    },

    async cancelOrder() {
      this.submitting = true;
      try {
        const order = await api.post(`/api/partner/orders/${this.editingOrder.id}/cancel`, {});
        this.cancelOpen = false;
        this.cartOpen = false;
        toast.success(`Заказ ${order.number} отменён`);
        const dd = await api.get('/api/partner/delivery-dates');
        this.dates = dd.dates;
        this.loadedAt = Date.now();
        this.nowTs = Date.now();
        this.applyDate(this.current, { silent: true });
      } catch (e) {
        toast.error(e.message);
      } finally {
        this.submitting = false;
      }
    },

    // ---------- оформление ----------
    money: (v) => fmt.money(v),
    stepHint(p) {
      if (p.order_step === 1) return `от ${p.min_qty} шт`;
      return `кратно ${p.order_step} шт · от ${p.min_qty}`;
    },
    art(p) { return bakeryArt(p.category_slug, p.color); },
  }));
});
