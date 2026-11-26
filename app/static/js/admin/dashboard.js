/**
 * Дашборд администратора: график динамики заказов по дням (Chart.js).
 *
 * Принципы оформления графика:
 *  - одна ось Y (никаких двойных шкал): «Сумма» и «Штуки» переключаются, а не наслаиваются;
 *  - один ряд — один цвет бренда (оранжевый); завтрашний день — это ПЛАН, он отличается
 *    штриховкой (а не только цветом), чтобы разница читалась и при нарушениях цветовосприятия;
 *  - тонкие столбцы со скруглёнными концами, приглушённая сетка, подсказка при наведении;
 *  - рядом доступен табличный вид тех же данных.
 */
document.addEventListener('alpine:init', () => {
  const ORANGE = '#F26A1B';
  const ORANGE_HOVER = '#D9550C';
  const INK = '#1F1A17';
  const MUTED = '#6B6159';
  const GRID = '#F0E7DC';

  /** Штриховка для столбца «план»: оранжевые диагонали на светлом фоне. */
  function hatch(ctx) {
    const c = document.createElement('canvas');
    c.width = c.height = 8;
    const g = c.getContext('2d');
    g.fillStyle = '#FFE3D0';
    g.fillRect(0, 0, 8, 8);
    g.strokeStyle = ORANGE;
    g.lineWidth = 2;
    g.beginPath();
    g.moveTo(0, 8); g.lineTo(8, 0);
    g.moveTo(-2, 2); g.lineTo(2, -2);
    g.moveTo(6, 10); g.lineTo(10, 6);
    g.stroke();
    return ctx.createPattern(c, 'repeat');
  }

  Alpine.data('dashboardChart', (data) => {
  // Экземпляр Chart.js храним ВНЕ реактивного состояния Alpine: иначе Alpine оборачивает его
  // в Proxy, и chart.update() уходит в бесконечную рекурсию (Maximum call stack size exceeded).
  let chart = null;

  return {
    metric: 'amount',     // amount | pieces
    view: 'chart',        // chart | table
    series: data.series,

    init() {
      this.$nextTick(() => this.draw());
      this.$watch('metric', () => this.update());
      this.$watch('view', (v) => { if (v === 'chart') this.$nextTick(() => this.draw()); });
    },

    values() { return this.series.map((d) => d[this.metric]); },
    fmtValue(v) { return this.metric === 'amount' ? fmt.money(v) : `${fmt.number(v)} шт`; },

    draw() {
      const canvas = this.$refs.canvas;
      if (!canvas || typeof Chart === 'undefined') return;
      if (chart) chart.destroy();
      const ctx = canvas.getContext('2d');
      const last = this.series.length - 1;
      const planFill = hatch(ctx);
      const self = this;

      Chart.defaults.font.family = 'Manrope, system-ui, sans-serif';
      Chart.defaults.font.weight = '600';
      Chart.defaults.color = MUTED;

      chart = new Chart(ctx, {
        type: 'bar',
        data: {
          labels: this.series.map((d) => d.label),
          datasets: [{
            data: this.values(),
            backgroundColor: this.series.map((_, i) => (i === last ? planFill : ORANGE)),
            hoverBackgroundColor: this.series.map((_, i) => (i === last ? planFill : ORANGE_HOVER)),
            borderColor: this.series.map((_, i) => (i === last ? ORANGE : 'transparent')),
            borderWidth: this.series.map((_, i) => (i === last ? 1.5 : 0)),
            borderRadius: { topLeft: 4, topRight: 4 },   // скругление только у «конца» столбца
            borderSkipped: 'bottom',
            barPercentage: 0.62,
            categoryPercentage: 0.9,
            maxBarThickness: 34,
          }],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          animation: { duration: 450 },
          layout: { padding: { top: 8 } },
          plugins: {
            legend: { display: false },      // один ряд — легенда не нужна, ряд назван в заголовке
            tooltip: {
              backgroundColor: INK,
              titleColor: '#fff',
              bodyColor: '#EDE5DC',
              padding: 12,
              cornerRadius: 12,
              displayColors: false,
              titleFont: { weight: '800' },
              callbacks: {
                title: (items) => {
                  const d = self.series[items[0].dataIndex];
                  return d.full + (items[0].dataIndex === last ? ' · план (завтра)' : '');
                },
                label: (item) => {
                  const d = self.series[item.dataIndex];
                  return [self.fmtValue(item.raw), `${d.orders} ${fmt.plural(d.orders, ['заказ', 'заказа', 'заказов'])} · ${fmt.number(d.pieces)} шт`];
                },
              },
            },
          },
          scales: {
            x: {
              grid: { display: false },
              border: { color: GRID },
              ticks: { font: { size: 11 }, maxRotation: 0, autoSkip: true, autoSkipPadding: 6 },
            },
            y: {
              beginAtZero: true,
              grid: { color: GRID, drawTicks: false },
              border: { display: false },
              ticks: {
                padding: 8,
                font: { size: 11 },
                maxTicksLimit: 5,
                callback: (v) => (self.metric === 'amount' ? (v >= 1000 ? `${v / 1000} тыс` : v) : v),
              },
            },
          },
        },
      });
    },

    update() {
      if (!chart) return this.draw();
      chart.data.datasets[0].data = this.values();
      chart.update();
    },

    // Итоги за 7 дней (без завтрашнего плана) — подпись под заголовком графика
    get factTotal() { return this.series.slice(0, -1).reduce((s, d) => s + d[this.metric], 0); },
    get factAvg() {
      const days = this.series.slice(0, -1).filter((d) => d[this.metric] > 0);
      return days.length ? this.factTotal / days.length : 0;
    },
  };
  });
});
