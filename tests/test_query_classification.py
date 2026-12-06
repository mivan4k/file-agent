"""
Уровень 1. Классификация запросов и детерминированный фильтр.
"""
import pytest

import main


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
        "Все файлы",                     
        "покажи все",
        "список файлов",
        "какие файлы есть на сервере?",  
        "что есть в архиве",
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
        "имя больше 5 символов",
        "шестая буква а",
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
    "ab.txt",
    "abc.txt",
    "test.txt",
    "абед.txt",
    "docs/план.txt",
    "Ёлка.jpg",
    "счета/счет_001.pdf",
    "Makefile",
    ".gitignore",
]


@pytest.mark.parametrize(
    "query, expected",
    [
        ("третья буква е", ["абед.txt", "счета/счет_001.pdf"]),  # с-ч-Е
        ("вторая буква б", ["абед.txt"]),
        ("первая буква е", ["Ёлка.jpg"]),                    # ё нормализуется в е
        ("5 буква е", ["Makefile"]),                         # M-a-k-e-f-i-l-e -> 5-я 'f', но... см. ниже!
        ("начинается на сч", ["счета/счет_001.pdf"]),        # смотрим только имя, не папку
        ("заканчивается на ка", ["Ёлка.jpg"]),
        ("последняя буква t", ["test.txt"]),
        ("короче 4 символов", ["ab.txt", "abc.txt"]),        # расширение не считается
        ("меньше 3 символов", ["ab.txt"]),
        ("длиннее 4 символов", ["счета/счет_001.pdf", "Makefile", ".gitignore"]),
        ("с цифрами", ["счета/счет_001.pdf"]),
        ("без цифр", ["ab.txt", "abc.txt", "test.txt", "абед.txt", "docs/план.txt", "Ёлка.jpg", "Makefile", ".gitignore"]),
        ("содержит букву л", ["docs/план.txt", "Ёлка.jpg"]),
        (
            "не содержит букву л",
            ["ab.txt", "abc.txt", "test.txt", "абед.txt", "счета/счет_001.pdf", "Makefile", ".gitignore"],
        ),
    ],
)
def test_filter_deterministic(query, expected):
    assert sorted(main.filter_files_deterministic(query, FILES)) == sorted(expected)


def test_filter_deterministic_returns_none_for_unknown_query():
    # None — сигнал «не понял, передай ИИ». Пустой список означал бы «понял, ничего не нашёл».
    assert main.filter_files_deterministic("файлы похожие на отчет", FILES) is None
