"""
Уровень 1. Классификация запросов и детерминированный фильтр.

Здесь же — пример работы с ИЗВЕСТНЫМИ БАГАМИ через xfail(strict=True):
  * тест описывает, как ДОЛЖНО работать;
  * пока баг не исправлен, тест помечен xfail и не «краснит» прогон;
  * когда баг исправят, тест неожиданно пройдёт (XPASS), и из-за strict=True
    прогон упадёт — это напоминание снять пометку xfail.
"""
import pytest

import main

KNOWN_BUG = pytest.mark.xfail(strict=True, reason="известный баг, см. TESTING.md")


# ------------------------------------------------------------
# check_is_general_request: «покажи всё» vs конкретный поиск
# ------------------------------------------------------------
@pytest.mark.parametrize(
    "query",
    [
        "все",
        "файлы",
        "все файлы",
        "покажи все файлы",
        "какие файлы есть",
        "Все файлы",                      # регистр
        pytest.param("покажи все", marks=KNOWN_BUG),
        pytest.param("список файлов", marks=KNOWN_BUG),
        pytest.param("какие файлы есть на сервере?", marks=KNOWN_BUG),  # пример из промпта!
        pytest.param("что есть в архиве", marks=KNOWN_BUG),
    ],
)
def test_general_request_detected(query):
    assert main.check_is_general_request(query) is True


@pytest.mark.parametrize(
    "query",
    [
        "все файлы про отчет",
        "найди договор",
        "покажи все отчеты",
        "отчет по продажам",
    ],
)
def test_specific_request_is_not_general(query):
    assert main.check_is_general_request(query) is False


# ------------------------------------------------------------
# is_complex_query: нужно ли идти в фильтр по буквам/длине
# ------------------------------------------------------------
@pytest.mark.parametrize(
    "query",
    [
        "третья буква е",
        "начинается на сч",
        "заканчивается на ка",
        "длиннее 5 символов",
        "содержит букву л",
        pytest.param("имя больше 5 символов", marks=KNOWN_BUG),
        pytest.param("шестая буква а", marks=KNOWN_BUG),
    ],
)
def test_complex_query_detected(query):
    assert main.is_complex_query(query) is True


@pytest.mark.parametrize("query", ["найди отчет", "договор аренды", "фото кота"])
def test_simple_query_is_not_complex(query):
    assert main.is_complex_query(query) is False


# ------------------------------------------------------------
# filter_files_deterministic
# ------------------------------------------------------------
FILES = [
    "abc.txt",
    "test.txt",
    "абед.txt",
    "docs/план.txt",
    "Ёлка.jpg",
    "счета/счет_001.pdf",
    "Makefile",
]


@pytest.mark.parametrize(
    "query, expected",
    [
        ("третья буква е", ["абед.txt", "счета/счет_001.pdf"]),  # с-ч-Е
        ("вторая буква б", ["абед.txt"]),
        ("первая буква е", ["Ёлка.jpg"]),                    # ё нормализуется в е
        ("начинается на сч", ["счета/счет_001.pdf"]),        # смотрим только имя, не папку
        ("заканчивается на ка", ["Ёлка.jpg"]),
        ("последняя буква t", ["test.txt"]),
        ("короче 4 символов", ["abc.txt"]),                  # расширение не считается
        ("длиннее 4 символов", ["счета/счет_001.pdf", "Makefile"]),
        ("с цифрами", ["счета/счет_001.pdf"]),
        ("содержит букву л", ["docs/план.txt", "Ёлка.jpg"]),
        pytest.param(
            "не содержит букву л",
            ["abc.txt", "test.txt", "абед.txt", "счета/счет_001.pdf", "Makefile"],
            marks=KNOWN_BUG,  # срабатывает ветка «содержит», а не «не содержит»
        ),
    ],
)
def test_filter_deterministic(query, expected):
    assert sorted(main.filter_files_deterministic(query, FILES)) == sorted(expected)


def test_filter_deterministic_returns_none_for_unknown_query():
    # None — сигнал «не понял, передай ИИ». Пустой список означал бы «понял, ничего не нашёл».
    assert main.filter_files_deterministic("файлы похожие на отчет", FILES) is None


# TODO: кейсы «без цифр», «5 буква е», «меньше 3 символов»,
#               файл без расширения (Makefile), файл-«точка» (.gitignore).
