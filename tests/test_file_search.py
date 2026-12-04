"""
Уровень 2. Работа с файловой системой.

Фикстура docs_dir копирует tests/fixtures/archive во временную папку,
тест передаёт её в функцию явно: docs_dir=docs_dir. Каждый тест получает свежую копию —
тесты не влияют друг на друга и не трогают реальную папку my_documents.
"""
import pytest

import main
from helpers import norm


def test_get_all_files_recursive_sees_nested_folders(docs_dir):
    files = norm(main.get_all_files_recursive(docs_dir))
    assert len(files) == 20
    assert "фото/кот.jpg" in files
    assert "проекты/ии-агент/техзадание.docx" in files


def test_get_all_files_recursive_missing_dir(tmp_path):
    assert main.get_all_files_recursive(tmp_path / "нет_такой_папки") == []


@pytest.mark.parametrize(
    "keyword, expected",
    [
        # ё/е и регистр не важны
        ("отчет", ["Отчёт_по_продажам_2024.xlsx", "отчет_квартал_1.docx"]),
        ("Договор", ["Договор поставки 15.docx", "договор_аренды.pdf"]),
        # поиск по расширению
        ("pdf", ["договор_аренды.pdf", "счета/счет_001.pdf", "счета/счет_002.pdf"]),
        # словоформы
        ("презентации", ["Презентация компании.pptx"]),
        ("морем", ["фото/отпуск_море.png"]),
        # файлы в подпапках
        ("техзадание", ["проекты/ии-агент/техзадание.docx"]),
    ],
)
def test_search_by_keyword(docs_dir, keyword, expected):
    assert norm(main.search_by_keyword(keyword, docs_dir)) == norm(expected)


@pytest.mark.parametrize("keyword", ["", "я", "несуществующийфайл"])
def test_search_by_keyword_returns_empty(docs_dir, keyword):
    assert main.search_by_keyword(keyword, docs_dir) == []


def test_search_does_not_match_folder_name(docs_dir):
    # Папка называется "фото", но в именах файлов этого слова нет.
    # Сейчас поиск идёт только по именам файлов — фиксируем это поведение.
    # Если решите искать и по папкам — тест нужно будет осознанно поменять.
    assert main.search_by_keyword("фото", docs_dir) == []


# TODO: "кот" — не найдёт ли лишнего? "счет" vs "счета"? "xlsx"? "2024"?
