/**
 * SVG-заглушка вместо фото: тёплый градиент цвета категории + силуэт изделия.
 * Выглядит аккуратно и единообразно, пока цех не загрузил настоящие фотографии.
 */
window.bakeryArt = function (slug, color) {
  const shapes = {
    cinnabons: '<path d="M60 26a26 26 0 1 0 26 26 18 18 0 0 0-18-18 11 11 0 0 0-11 11 5 5 0 0 0 5 5" fill="none" stroke="#fff" stroke-width="7" stroke-linecap="round"/>',
    croissants: '<path d="M22 62c4-20 20-32 38-32s34 12 38 32c-8-6-15-8-22-8l-6 14H50l-6-14c-7 0-14 2-22 8z" fill="#fff" opacity=".95"/><path d="M50 40l4 14M70 40l-4 14M60 32v22" stroke="' + color + '" stroke-width="3" stroke-linecap="round" opacity=".55"/>',
    puffs: '<rect x="34" y="26" width="52" height="52" rx="10" transform="rotate(45 60 52)" fill="#fff" opacity=".95"/><circle cx="60" cy="52" r="9" fill="' + color + '" opacity=".75"/>',
    tarts: '<circle cx="60" cy="52" r="28" fill="#fff" opacity=".95"/><circle cx="60" cy="52" r="19" fill="' + color + '" opacity=".8"/><circle cx="54" cy="47" r="3" fill="#fff" opacity=".8"/>',
    seasonal: '<path d="M60 26a26 26 0 1 0 26 26 18 18 0 0 0-18-18 11 11 0 0 0-11 11 5 5 0 0 0 5 5" fill="none" stroke="#fff" stroke-width="7" stroke-linecap="round"/><circle cx="88" cy="28" r="6" fill="#fff"/><circle cx="97" cy="36" r="5" fill="#fff" opacity=".85"/>',
  };
  const shape = shapes[slug] || shapes.cinnabons;
  const id = 'g' + Math.random().toString(36).slice(2, 8);
  return `<svg viewBox="0 0 120 104" preserveAspectRatio="xMidYMid slice" class="w-full h-full">
    <defs><linearGradient id="${id}" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#FFD978"/><stop offset=".6" stop-color="${color}" stop-opacity=".85"/><stop offset="1" stop-color="${color}"/>
    </linearGradient></defs>
    <rect width="120" height="104" fill="url(#${id})"/>
    <circle cx="104" cy="8" r="34" fill="#fff" opacity=".12"/>
    ${shape}
  </svg>`;
};
