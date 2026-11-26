/**
 * Конструктор ТТК (технико-технологической карты).
 *
 * Администратор задаёт рецепт на «выход» N изделий: ингредиент + количество в г / мл / шт.
 * Себестоимость и маржа пересчитываются на клиенте при каждом изменении по той же формуле,
 * что и на сервере (app/services/costing_service.py):
 *   строка   = количество / k × цена_за_единицу   (k = 1000 для кг и л, 1 для шт)
 *   1 шт     = Σ строк / выход × (1 + потери% / 100)
 *   маржа %  = (цена − себестоимость) / цена × 100
 * После сохранения сервер возвращает точный расчёт — он и считается эталоном.
 */
document.addEventListener('alpine:init', () => {
  const FACTOR = { kg: 1000, l: 1000, pcs: 1 };

  Alpine.data('techcardBuilder', (productId) => ({
    loading: true,
    saving: false,
    product: null,
    ingredients: [],
    rows: [],            // [{ ingredient_id, quantity }]
    output_qty: 1,
    waste_percent: 0,
    process_notes: '',
    saved: '',           // снимок сохранённого состояния — для отслеживания изменений
    addId: '',

    async init() {
      try {
        const [card, ings] = await Promise.all([
          api.get(`/api/admin/techcards/${productId}`), api.get('/api/admin/ingredients'),
        ]);
        this.ingredients = ings;
        this.apply(card);
      } catch (e) { toast.error(e.message); } finally { this.loading = false; }

      // Предупреждение о несохранённых изменениях при уходе со страницы
      window.addEventListener('beforeunload', (ev) => { if (this.dirty) { ev.preventDefault(); ev.returnValue = ''; } });
    },

    apply(card) {
      this.product = card.product;
      this.output_qty = card.output_qty;
      this.waste_percent = card.waste_percent;
      this.process_notes = card.process_notes;
      this.rows = card.items.map((i) => ({ ingredient_id: i.ingredient_id, quantity: i.quantity }));
      this.saved = this.snapshot();
    },
    snapshot() { return JSON.stringify([this.rows, Number(this.output_qty), Number(this.waste_percent), this.process_notes]); },
    get dirty() { return !this.loading && this.snapshot() !== this.saved; },

    // ---------- строки рецепта ----------
    ing(id) { return this.ingredients.find((i) => i.id === Number(id)); },
    get available() {
      const used = new Set(this.rows.map((r) => Number(r.ingredient_id)));
      return this.ingredients.filter((i) => !used.has(i.id));
    },
    addRow() {
      if (!this.addId) return toast.warning('Выберите ингредиент из списка');
      const i = this.ing(this.addId);
      this.rows.push({ ingredient_id: i.id, quantity: i.unit === 'pcs' ? 1 : 10 });
      this.addId = '';
      this.$nextTick(() => { const inputs = this.$root.querySelectorAll('[data-qty]'); inputs[inputs.length - 1]?.select(); });
    },
    removeRow(idx) { this.rows.splice(idx, 1); },

    // ---------- расчёты ----------
    lineCost(r) {
      const i = this.ing(r.ingredient_id);
      const q = Number(r.quantity);
      return i && q > 0 ? (q / FACTOR[i.unit]) * i.price_per_unit : 0;
    },
    get rawTotal() { return this.rows.reduce((s, r) => s + this.lineCost(r), 0); },
    get perItemRaw() { return this.rawTotal / Math.max(1, Number(this.output_qty) || 1); },
    get unitCost() { return this.perItemRaw * (1 + (Number(this.waste_percent) || 0) / 100); },
    get price() { return this.product ? this.product.wholesale_price : 0; },
    get profit() { return this.price - this.unitCost; },
    get margin() { return this.price ? (this.profit / this.price) * 100 : 0; },
    get marginLevel() { return this.margin < 35 ? 'low' : (this.margin < 50 ? 'mid' : 'good'); },
    /** Цена, при которой маржа составит 50% — подсказка для ценообразования. */
    get priceFor50() { return this.unitCost * 2; },
    share(r) { return this.rawTotal ? (this.lineCost(r) / this.rawTotal) * 100 : 0; },
    /** Масса теста/начинки на одно изделие (только весовые ингредиенты, г и мл). */
    get massPerItem() {
      const grams = this.rows.reduce((s, r) => { const i = this.ing(r.ingredient_id); return s + (i && i.unit !== 'pcs' ? Number(r.quantity) || 0 : 0); }, 0);
      return grams / Math.max(1, Number(this.output_qty) || 1);
    },

    // ---------- сохранение ----------
    validate() {
      if (!this.rows.length) { toast.error('Добавьте хотя бы один ингредиент'); return false; }
      if (this.rows.some((r) => !(Number(r.quantity) > 0))) { toast.error('Количество каждого ингредиента должно быть больше 0'); return false; }
      if (!(Number(this.output_qty) >= 1)) { toast.error('Выход — минимум 1 изделие'); return false; }
      const w = Number(this.waste_percent);
      if (!(w >= 0 && w <= 50)) { toast.error('Потери — от 0 до 50%'); return false; }
      return true;
    },
    async save() {
      if (!this.validate()) return;
      this.saving = true;
      try {
        const card = await api.put(`/api/admin/techcards/${productId}`, {
          output_qty: Number(this.output_qty), waste_percent: Number(this.waste_percent),
          process_notes: this.process_notes,
          items: this.rows.map((r) => ({ ingredient_id: Number(r.ingredient_id), quantity: Number(r.quantity) })),
        });
        this.apply(card);
        toast.success(`ТТК сохранена: себестоимость ${fmt.money(card.unit_cost, 2)}, маржа ${card.margin_percent.toFixed(1).replace('.', ',')}%`);
      } catch (e) { toast.error(e.message); } finally { this.saving = false; }
    },
    async reset() {
      const card = await api.get(`/api/admin/techcards/${productId}`);
      this.apply(card);
      toast.info('Изменения отменены');
    },

    // ---------- форматирование ----------
    money: (v, d = 2) => fmt.money(v, d),
    pct: (v) => `${(v || 0).toFixed(1).replace('.', ',')}%`,
  }));
});
