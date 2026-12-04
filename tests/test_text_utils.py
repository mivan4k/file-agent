"""
Уровень 1. Чистые функции: вход -> выход, без файлов и сети.

Самые дешёвые и быстрые тесты. Приём — параметризация:
одна функция теста, таблица «вход / ожидание».
"""
import pytest

import main


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("Отчёт", "отчет"),          # регистр + ё -> е
        ("  план  ", "план"),        # пробелы по краям
        ("ЁЛКА", "елка"),            # заглавная Ё
        ("", ""),
    ],
)
def test_normalize_text(raw, expected):
    assert main.normalize_text(raw) == expected


@pytest.mark.parametrize(
    "word, must_contain",
    [
        ("отчеты", "отчет"),          # множественное число -> основа
        ("продажам", "продаж"),       # окончание -ам
        ("презентации", "презентаци"),
        ("морем", "мор"),
        ("Договор", "договор"),       # само слово тоже в вариантах (в нижнем регистре)
    ],
)
def test_get_word_variants_contains_stem(word, must_contain):
    assert must_contain in main.get_word_variants(word)


def test_get_word_variants_never_shorter_than_3_chars():
    # Защита от слишком «жадных» вариантов вроде "от" или "до",
    # которые совпадут почти с любым именем файла.
    for word in ["отчет", "договоры", "кот", "счета"]:
        variants = main.get_word_variants(word)
        short = [v for v in variants if len(v) < 3 and v != main.normalize_text(word)]
        assert short == [], f"{word!r} -> слишком короткие варианты {short}"


@pytest.mark.parametrize("word, expected", [("", []), ("я", ["я"])])
def test_get_word_variants_short_input(word, expected):
    assert main.get_word_variants(word) == expected


# TODO: тест на то, что для "docx" варианты включают "doc".
# Подумайте: это фича или баг? Какие файлы найдутся по запросу "docx",
# если в архиве есть "docs_index.txt"?
