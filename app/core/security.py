"""
Безопасность: хэширование паролей и генерация учётных данных.

Используем bcrypt — адаптивный алгоритм с «солью»: даже одинаковые
пароли дают разные хэши, а подбор перебором очень медленный.
"""
import re
import secrets
import string

import bcrypt

# bcrypt учитывает только первые 72 байта пароля — ограничиваем явно
_BCRYPT_MAX_BYTES = 72


def hash_password(password: str) -> str:
    """Возвращает bcrypt-хэш пароля (строка ~60 символов)."""
    raw = password.encode("utf-8")[:_BCRYPT_MAX_BYTES]
    return bcrypt.hashpw(raw, bcrypt.gensalt(rounds=12)).decode("ascii")


def verify_password(password: str, password_hash: str) -> bool:
    """Проверяет пароль против хэша. Сравнение — за постоянное время."""
    try:
        return bcrypt.checkpw(password.encode("utf-8")[:_BCRYPT_MAX_BYTES], password_hash.encode("ascii"))
    except (ValueError, TypeError):
        return False


def generate_password(length: int = 10) -> str:
    """
    Генерирует читаемый случайный пароль для новой кофейни.
    Исключены похожие символы (0/O, 1/l/I), чтобы пароль легко продиктовать.
    """
    alphabet = "".join(c for c in string.ascii_letters + string.digits if c not in "0O1lI")
    while True:
        pwd = "".join(secrets.choice(alphabet) for _ in range(length))
        # Гарантируем наличие цифры, строчной и заглавной буквы
        if re.search(r"\d", pwd) and re.search(r"[a-z]", pwd) and re.search(r"[A-Z]", pwd):
            return pwd


_TRANSLIT = str.maketrans({
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e", "ж": "zh",
    "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "ң": "n",
    "о": "o", "ө": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ү": "u",
    "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sch", "ъ": "", "ы": "y",
    "ь": "", "э": "e", "ю": "yu", "я": "ya",
})


def generate_login(name: str) -> str:
    """Строит логин из названия кофейни: «Кофейня Зерно» → «zerno»."""
    base = name.lower().replace("кофейня", "").translate(_TRANSLIT)
    base = re.sub(r"[^a-z0-9]+", "_", base).strip("_")
    return (base or "partner")[:40]
