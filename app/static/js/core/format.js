/**
 * Форматирование на клиенте — совпадает с серверным (app/core/formatting.py).
 *   fmt.money(12450)  → «12 450 сом»
 *   fmt.countdown(3725) → «01:02:05»
 */
window.fmt = {
  number(v, decimals = 0) {
    return Number(v || 0)
      .toLocaleString('ru-RU', { minimumFractionDigits: decimals, maximumFractionDigits: decimals })
      .replace(/\s/g, ' ');
  },
  money(v, decimals = 0) {
    return `${this.number(v, decimals)} сом`;
  },
  /** Склонение по числу: plural(3, ['заказ', 'заказа', 'заказов']) → «заказа». */
  plural(n, forms) {
    const a = Math.abs(n) % 100, b = a % 10;
    if (a > 10 && a < 20) return forms[2];
    if (b === 1) return forms[0];
    if (b >= 2 && b <= 4) return forms[1];
    return forms[2];
  },
  countdown(totalSeconds) {
    const s = Math.max(0, Math.floor(totalSeconds));
    const h = String(Math.floor(s / 3600)).padStart(2, '0');
    const m = String(Math.floor((s % 3600) / 60)).padStart(2, '0');
    const sec = String(s % 60).padStart(2, '0');
    return `${h}:${m}:${sec}`;
  },
};

/**
 * Alpine-компонент таймера дедлайна.
 * Сервер передаёт момент дедлайна (ISO) и сколько секунд осталось по ЕГО часам —
 * так таймер не зависит от неправильно выставленного времени на телефоне.
 */
document.addEventListener('alpine:init', () => {
  Alpine.data('deadlineTimer', (secondsLeft) => ({
    endsAt: Date.now() + secondsLeft * 1000,
    left: secondsLeft,
    init() {
      this.tick();
      this._t = setInterval(() => this.tick(), 1000);
    },
    destroy() { clearInterval(this._t); },
    tick() {
      this.left = Math.max(0, Math.round((this.endsAt - Date.now()) / 1000));
      if (this.left === 0) clearInterval(this._t);
    },
    get text() { return fmt.countdown(this.left); },
    get urgent() { return this.left > 0 && this.left < 3600; },   // меньше часа
    get closed() { return this.left === 0; },
  }));
});
