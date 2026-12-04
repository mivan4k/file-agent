"""
Уровень 5. Качество поиска с НАСТОЯЩИМ GigaChat (eval-набор).

По умолчанию пропускается. Запуск:
    pytest --run-llm -m llm

Особенности:
  * ответы модели недетерминированы — проверяем «ожидаемые файлы найдены»,
    а не точное совпадение списка;
  * один упавший кейс — повод посмотреть debug, а не обязательно баг;
  * тесты тратят токены — не запускайте их на каждый коммит.
"""
import pytest

import main
from helpers import norm

pytestmark = pytest.mark.llm

# (запрос, файлы, которые ОБЯЗАТЕЛЬНО должны найтись)
CASES = [
    ("найди отчеты по продажам", ["Отчёт_по_продажам_2024.xlsx"]),
    ("где договор аренды?", ["договор_аренды.pdf"]),
    ("покажи презентации", ["Презентация компании.pptx"]),
    ("find the budget", ["бюджет.xlsx"]),                    # английский запрос
    ("фотки с отпуска", ["фото/отпуск_море.png"]),
    ("какие есть счета", ["счета/счет_001.pdf", "счета/счет_002.pdf"]),
    # TODO: добавить 10-20 реальных запросов пользователей
]


@pytest.mark.parametrize("query, must_find", CASES)
def test_search_quality(docs_dir, query, must_find):
    phrases, found, debug = main.smart_search(query, docs_dir=docs_dir)  # llm по умолчанию — настоящий GigaChat
    missing = set(must_find) - set(norm(found))
    assert not missing, f"Не найдено: {missing}\nФразы: {phrases}\n{debug}"
