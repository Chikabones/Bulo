/**
 * Текущий филиал кабинета кофейни (Alpine.store('branch')).
 *
 *  - бариста всегда работает за свой филиал — переключателя у него нет;
 *  - управляющий сети выбирает точку в шапке; выбор запоминается в браузере
 *    и действует на вкладках «Заказ», «Списания» и «Мои заявки».
 * Сервер всё равно проверяет, что филиал принадлежит сети пользователя.
 */
document.addEventListener('alpine:init', () => {
  const boot = window.BULO_CLIENT || { userId: 0, branches: [], homeBranchId: null, isManager: false };
  const key = `bulo_branch_${boot.userId}`;
  const valid = (id) => boot.branches.some((b) => b.id === id && b.is_active);
  const saved = Number(localStorage.getItem(key));

  Alpine.store('branch', {
    list: boot.branches,
    isManager: boot.isManager,
    id: valid(saved) ? saved : boot.homeBranchId,
    get current() { return this.list.find((b) => b.id === this.id) || null; },
    get active() { return this.list.filter((b) => b.is_active); },
    set(id) {
      id = Number(id);
      if (!valid(id) || id === this.id) return;
      this.id = id;
      localStorage.setItem(key, String(id));
      window.dispatchEvent(new CustomEvent('branch-changed', { detail: id }));
    },
  });
});
