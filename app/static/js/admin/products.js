/**
 * Каталог продукции (админ): список с себестоимостью и маржой, стоп-лист,
 * создание / редактирование в модальном окне, архив.
 */
document.addEventListener('alpine:init', () => {
  const EMPTY = { name: '', category_id: '', description: '', weight_g: '', order_step: 1, min_qty: 1,
    wholesale_price: '', is_available: true };

  Alpine.data('productsAdmin', () => ({
    loading: true,
    items: [],
    categories: [],
    search: '',
    cat: '',
    avail: 'all',            // all | on | stop
    archived: false,
    form: { ...EMPTY },
    editId: null,
    formOpen: false,
    saving: false,
    errors: {},
    confirm: null,           // позиция, которую подтверждаем убрать в архив

    async init() {
      this.categories = await api.get('/api/admin/categories').catch((e) => { toast.error(e.message); return []; });
      await this.load();
    },

    async load() {
      this.loading = true;
      try {
        this.items = await api.get(`/api/admin/products?archived=${this.archived}`);
      } catch (e) { toast.error(e.message); } finally { this.loading = false; }
    },

    get filtered() {
      const q = this.search.trim().toLowerCase();
      return this.items.filter((p) =>
        (!q || p.name.toLowerCase().includes(q)) &&
        (!this.cat || p.category_id === Number(this.cat)) &&
        (this.avail === 'all' || (this.avail === 'on' ? p.is_available : !p.is_available)));
    },

    // ---------- сводка ----------
    get stats() {
      const active = this.items;
      const withRecipe = active.filter((p) => p.has_recipe);
      const avgMargin = withRecipe.length ? withRecipe.reduce((s, p) => s + p.margin_percent, 0) / withRecipe.length : 0;
      return {
        total: active.length,
        stop: active.filter((p) => !p.is_available).length,
        noRecipe: active.length - withRecipe.length,
        avgMargin,
      };
    },

    // ---------- стоп-лист ----------
    async toggle(p) {
      const next = !p.is_available;
      p.is_available = next;  // оптимистичное обновление интерфейса
      try {
        await api.patch(`/api/admin/products/${p.id}/availability`, { is_available: next });
        next ? toast.success(`«${p.name}» снова в продаже`) : toast.warning(`«${p.name}» в стоп-листе — кофейни её не видят`);
      } catch (e) {
        p.is_available = !next;
        toast.error(e.message);
      }
    },

    // ---------- форма ----------
    openCreate() {
      this.editId = null;
      this.form = { ...EMPTY, category_id: this.categories[0]?.id || '' };
      this.errors = {};
      this.formOpen = true;
    },
    openEdit(p) {
      this.editId = p.id;
      this.form = {
        name: p.name, category_id: p.category_id, description: p.description, weight_g: p.weight_g,
        order_step: p.order_step, min_qty: p.min_qty, wholesale_price: p.wholesale_price, is_available: p.is_available,
      };
      this.errors = {};
      this.formOpen = true;
    },

    /** Клиентская валидация (те же правила проверяет сервер). */
    validate() {
      const f = this.form, e = {};
      if (f.name.trim().length < 2) e.name = 'Укажите название';
      if (!f.category_id) e.category_id = 'Выберите категорию';
      if (!(Number(f.weight_g) > 0)) e.weight_g = 'Вес больше 0';
      if (!(Number(f.wholesale_price) > 0)) e.wholesale_price = 'Цена больше 0';
      const step = Number(f.order_step), min = Number(f.min_qty);
      if (!(step >= 1)) e.order_step = 'Шаг от 1';
      if (!(min >= step) || min % step) e.min_qty = `Не меньше шага и кратно ${step || 1}`;
      this.errors = e;
      return !Object.keys(e).length;
    },

    async save() {
      if (!this.validate()) return;
      this.saving = true;
      const body = {
        ...this.form,
        category_id: Number(this.form.category_id), weight_g: Number(this.form.weight_g),
        order_step: Number(this.form.order_step), min_qty: Number(this.form.min_qty),
        wholesale_price: Number(this.form.wholesale_price),
      };
      try {
        if (this.editId) {
          const p = await api.put(`/api/admin/products/${this.editId}`, body);
          this.items = this.items.map((x) => (x.id === p.id ? p : x));
          toast.success(`«${p.name}» сохранена`);
        } else {
          const p = await api.post('/api/admin/products', body);
          this.items.push(p);
          toast.success(`«${p.name}» добавлена. Заполните ТТК, чтобы посчитать себестоимость`, 6000);
        }
        this.formOpen = false;
      } catch (e) { toast.error(e.message); } finally { this.saving = false; }
    },

    // ---------- архив ----------
    async archive(p) {
      try {
        await api.post(`/api/admin/products/${p.id}/archive`);
        this.items = this.items.filter((x) => x.id !== p.id);
        this.confirm = null;
        toast.success(`«${p.name}» перемещена в архив`);
      } catch (e) { toast.error(e.message); }
    },
    async restore(p) {
      try {
        await api.post(`/api/admin/products/${p.id}/restore`);
        this.items = this.items.filter((x) => x.id !== p.id);
        toast.success(`«${p.name}» восстановлена (в стоп-листе — включите продажу)`);
      } catch (e) { toast.error(e.message); }
    },
    async switchArchive() { this.archived = !this.archived; await this.load(); },

    // ---------- вид ----------
    money: (v) => fmt.money(v),
    money2: (v) => fmt.money(v, 2),
    art: (p) => bakeryArt(p.category_slug, p.color),
    get previewMargin() {
      // Подсказка в форме: какой будет маржа при текущей себестоимости
      const p = this.items.find((x) => x.id === this.editId);
      const price = Number(this.form.wholesale_price);
      if (!p || !p.has_recipe || !(price > 0)) return null;
      return ((price - p.cost) / price) * 100;
    },
  }));
});
