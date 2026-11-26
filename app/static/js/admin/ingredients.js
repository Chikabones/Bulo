/**
 * Справочник сырья (админ): цены и остатки прямо в таблице, добавление/изменение/удаление,
 * вкладка «ТТК» — список изделий с себестоимостью и переходом в конструктор.
 */
document.addEventListener('alpine:init', () => {
  const EMPTY = { name: '', unit: 'kg', price_per_unit: '', stock_qty: 0 };

  Alpine.data('ingredientsAdmin', () => ({
    tab: new URLSearchParams(location.search).get('tab') === 'cards' ? 'cards' : 'raw',
    loading: true,
    items: [],
    products: [],
    search: '',
    form: { ...EMPTY },
    editId: null,
    formOpen: false,
    saving: false,
    errors: {},
    confirmDelete: null,
    units: [
      { value: 'kg', label: 'кг (в рецепте — граммы)' },
      { value: 'l', label: 'л (в рецепте — миллилитры)' },
      { value: 'pcs', label: 'шт (в рецепте — штуки)' },
    ],

    async init() {
      await this.load();
      this.$watch('tab', (t) => history.replaceState(null, '', t === 'cards' ? '?tab=cards' : location.pathname));
    },

    async load() {
      this.loading = true;
      try {
        [this.items, this.products] = await Promise.all([api.get('/api/admin/ingredients'), api.get('/api/admin/products')]);
      } catch (e) { toast.error(e.message); } finally { this.loading = false; }
    },

    get filtered() {
      const q = this.search.trim().toLowerCase();
      return this.items.filter((i) => !q || i.name.toLowerCase().includes(q));
    },
    get stockValue() { return this.items.reduce((s, i) => s + i.stock_value, 0); },

    // ---------- быстрое редактирование в таблице ----------
    async patch(i, field, raw) {
      const value = Number(String(raw).replace(',', '.'));
      if (!Number.isFinite(value) || value < 0) { toast.error('Введите неотрицательное число'); return this.load(); }
      if (value === i[field]) return;
      try {
        const upd = await api.patch(`/api/admin/ingredients/${i.id}`, { [field]: value });
        Object.assign(i, upd);
        toast.success(field === 'price_per_unit'
          ? `Цена «${i.name}» обновлена — себестоимость изделий пересчитана`
          : `Остаток «${i.name}»: ${fmt.number(upd.stock_qty, 3)} ${i.unit_label}`);
        if (field === 'price_per_unit') this.products = await api.get('/api/admin/products');
      } catch (e) { toast.error(e.message); this.load(); }
    },

    // ---------- форма ----------
    openCreate() { this.editId = null; this.form = { ...EMPTY }; this.errors = {}; this.formOpen = true; },
    openEdit(i) {
      this.editId = i.id;
      this.form = { name: i.name, unit: i.unit, price_per_unit: i.price_per_unit, stock_qty: i.stock_qty };
      this.errors = {};
      this.formOpen = true;
    },
    validate() {
      const e = {};
      if (this.form.name.trim().length < 2) e.name = 'Укажите название';
      if (!(Number(this.form.price_per_unit) >= 0) || this.form.price_per_unit === '') e.price_per_unit = 'Цена — число от 0';
      if (!(Number(this.form.stock_qty) >= 0)) e.stock_qty = 'Остаток — число от 0';
      this.errors = e;
      return !Object.keys(e).length;
    },
    async save() {
      if (!this.validate()) return;
      this.saving = true;
      const body = { ...this.form, price_per_unit: Number(this.form.price_per_unit), stock_qty: Number(this.form.stock_qty || 0) };
      try {
        if (this.editId) await api.put(`/api/admin/ingredients/${this.editId}`, body);
        else await api.post('/api/admin/ingredients', body);
        toast.success(this.editId ? 'Сырьё сохранено' : `«${body.name}» добавлено в справочник`);
        this.formOpen = false;
        await this.load();
      } catch (e) { toast.error(e.message); } finally { this.saving = false; }
    },
    async remove(i) {
      try {
        await api.del(`/api/admin/ingredients/${i.id}`);
        this.items = this.items.filter((x) => x.id !== i.id);
        toast.success(`«${i.name}» удалено`);
      } catch (e) { toast.error(e.message, 8000); } finally { this.confirmDelete = null; }
    },

    // ---------- вид ----------
    money: (v, d = 0) => fmt.money(v, d),
    qty: (v) => fmt.number(v, Number.isInteger(v) ? 0 : 3).replace(/,?0+$/, ''),
    art: (p) => bakeryArt(p.category_slug, p.color),
  }));
});
