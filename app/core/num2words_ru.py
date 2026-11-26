"""
Сумма прописью на русском языке в кыргызских сомах (для накладных).

    amount_in_words(Decimal("10975.50"))
    → «Десять тысяч девятьсот семьдесят пять сомов 50 тыйынов»

1 сом = 100 тыйынов. Оба слова мужского рода и склоняются одинаково:
1 сом, 2–4 сома, 5–20 сомов; 21 сом, 22 сома…
"""
from decimal import ROUND_HALF_UP, Decimal

_UNITS_M = ["", "один", "два", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять"]
_UNITS_F = ["", "одна", "две", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять"]
_TEENS = ["десять", "одиннадцать", "двенадцать", "тринадцать", "четырнадцать", "пятнадцать",
          "шестнадцать", "семнадцать", "восемнадцать", "девятнадцать"]
_TENS = ["", "", "двадцать", "тридцать", "сорок", "пятьдесят", "шестьдесят", "семьдесят",
         "восемьдесят", "девяносто"]
_HUNDREDS = ["", "сто", "двести", "триста", "четыреста", "пятьсот", "шестьсот", "семьсот",
             "восемьсот", "девятьсот"]

# (формы для 1 / 2–4 / 5+, женский род?)
_SCALES = [
    (("", "", ""), False),
    (("тысяча", "тысячи", "тысяч"), True),
    (("миллион", "миллиона", "миллионов"), False),
    (("миллиард", "миллиарда", "миллиардов"), False),
]


def plural(n: int, forms: tuple[str, str, str]) -> str:
    """Выбор формы слова по числу: plural(3, ("сом", "сома", "сомов")) → «сома»."""
    n = abs(n) % 100
    if 11 <= n <= 19:
        return forms[2]
    n %= 10
    if n == 1:
        return forms[0]
    if 2 <= n <= 4:
        return forms[1]
    return forms[2]


def _triad(n: int, feminine: bool) -> list[str]:
    words = [_HUNDREDS[n // 100]]
    rest = n % 100
    if 10 <= rest <= 19:
        words.append(_TEENS[rest - 10])
    else:
        words.append(_TENS[rest // 10])
        words.append((_UNITS_F if feminine else _UNITS_M)[rest % 10])
    return [w for w in words if w]


def int_to_words(n: int) -> str:
    """Целое число прописью (мужской род): 1001 → «одна тысяча один»."""
    if n == 0:
        return "ноль"
    parts: list[str] = []
    scale = 0
    while n > 0:
        triad = n % 1000
        if triad:
            forms, feminine = _SCALES[scale]
            words = _triad(triad, feminine)
            if scale:
                words.append(plural(triad, forms))
            parts = words + parts
        n //= 1000
        scale += 1
    return " ".join(parts)


def amount_in_words(amount) -> str:
    """Денежная сумма прописью в сомах и тыйынах (с заглавной буквы)."""
    value = Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    som = int(value)
    tyiyn = int((value - som) * 100)
    text = (f"{int_to_words(som)} {plural(som, ('сом', 'сома', 'сомов'))} "
            f"{tyiyn:02d} {plural(tyiyn, ('тыйын', 'тыйына', 'тыйынов'))}")
    return text[0].upper() + text[1:]
