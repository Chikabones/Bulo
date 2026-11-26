/**
 * Всплывающие уведомления (toast) на Alpine.store.
 * Вызов из любого места:  toast.success('Заказ оформлен')
 *                         toast.error('Неверный пароль')
 */
document.addEventListener('alpine:init', () => {
  Alpine.store('toasts', {
    items: [],
    _id: 0,
    push(type, message, timeout = 4200) {
      const id = ++this._id;
      this.items.push({ id, type, message, visible: true });
      if (timeout) setTimeout(() => this.dismiss(id), timeout);
    },
    dismiss(id) {
      const t = this.items.find((x) => x.id === id);
      if (!t) return;
      t.visible = false;                                   // запускаем анимацию скрытия
      setTimeout(() => { this.items = this.items.filter((x) => x.id !== id); }, 250);
    },
  });
});

// Удобный глобальный помощник
window.toast = {
  success: (m, t) => Alpine.store('toasts').push('success', m, t),
  error:   (m, t) => Alpine.store('toasts').push('error', m, t ?? 6000),
  warning: (m, t) => Alpine.store('toasts').push('warning', m, t),
  info:    (m, t) => Alpine.store('toasts').push('info', m, t),
};
