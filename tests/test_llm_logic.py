"""
Уровень 3. Логика вокруг LLM — с заглушкой вместо GigaChat.

Мы НЕ проверяем, насколько умна модель. Мы проверяем НАШ код:
  * как он разбирает ответ модели (в т.ч. «грязный»);
  * что он делает, если модель ошиблась, нагаллюцинировала или упала;
  * в какую ветку smart_search уходит запрос и вызывается ли LLM вообще.
"""
import pytest

import main
from helpers import norm


# ------------------------------------------------------------
# analyze_query_with_ai: разбор ответа модели
# ------------------------------------------------------------
@pytest.mark.parametrize(
    "llm_answer, expected",
    [
        ('["отчет", "продажа"]', ["отчет", "продажа"]),
        ('Конечно! Вот ключевые слова: ["отчет"] Надеюсь, помог.', ["отчет"]),  # мусор вокруг JSON
        ('[" Отчет "]', ["отчет"]),                                              # регистр/пробелы
        ('["a", "b1", "c2", "d3", "e4"]', ["b1", "c2", "d3"]),                  # <2 символов отброшено, максимум 3
    ],
)
def test_analyze_query_parses_llm_answer(fake_llm, llm_answer, expected):
    fake_llm.reply(llm_answer)
    assert main.analyze_query_with_ai("любой запрос", ["a.txt"], llm=fake_llm) == expected


@pytest.mark.parametrize(
    "llm_answer",
    [
        "Извините, я не понял запрос",   # нет JSON
        "[отчет, продажа]",              # невалидный JSON
        TimeoutError("GigaChat недоступен"),
    ],
)
def test_analyze_query_falls_back_to_query_words(fake_llm, llm_answer):
    fake_llm.reply(llm_answer)
    result = main.analyze_query_with_ai("Привет, найди договор аренды", [], llm=fake_llm)
    assert result == ["договор", "аренды"]  # стоп-слова и пунктуация отброшены


def test_analyze_query_sends_file_list_to_llm(fake_llm):
    fake_llm.reply('["план"]')
    main.analyze_query_with_ai("найди план", ["план.txt", "бюджет.xlsx"], llm=fake_llm)

    prompt = fake_llm.calls[0]["user"]
    assert "найди план" in prompt
    assert "- план.txt" in prompt
    assert "- бюджет.xlsx" in prompt


# ------------------------------------------------------------
# filter_files_with_ai: защита от галлюцинаций
# ------------------------------------------------------------
FILES = ["a.txt", "b.txt", "c.txt", "d.txt"]


def test_ai_filter_drops_files_not_in_list(fake_llm):
    fake_llm.reply('["a.txt", "выдуманный.txt"]')
    assert main.filter_files_with_ai("критерий", FILES, llm=fake_llm) == ["a.txt"]


def test_ai_filter_rejects_more_than_half(fake_llm):
    # Текущее поведение: если модель вернула >50% файлов, считаем это ошибкой.
    # Вопрос к дизайну: а если запрос «без цифр» и правда подходит почти всё?
    fake_llm.reply('["a.txt", "b.txt", "c.txt"]')
    assert main.filter_files_with_ai("критерий", FILES, llm=fake_llm) == []


def test_ai_filter_skips_llm_for_empty_list(fake_llm):
    assert main.filter_files_with_ai("критерий", [], llm=fake_llm) == []
    assert fake_llm.calls == []


# ------------------------------------------------------------
# smart_search: маршрутизация запроса
# ------------------------------------------------------------
def test_smart_search_general_request_no_llm(docs_dir, fake_llm):
    phrases, found, _ = main.smart_search("покажи все файлы", docs_dir=docs_dir, llm=fake_llm)
    assert phrases == ["все"]
    assert len(found) == 20
    assert fake_llm.calls == []  # для «покажи всё» модель не нужна


def test_smart_search_complex_query_uses_deterministic_filter(docs_dir, fake_llm):
    phrases, found, _ = main.smart_search("начинается на счет", docs_dir=docs_dir, llm=fake_llm)
    assert phrases == ["фильтр"]
    assert norm(found) == ["счета/счет_001.pdf", "счета/счет_002.pdf"]
    assert fake_llm.calls == []


def test_smart_search_uses_llm_keywords(docs_dir, fake_llm):
    fake_llm.reply('["договор"]')
    phrases, found, _ = main.smart_search("нужны договоры", docs_dir=docs_dir, llm=fake_llm)
    assert phrases == ["договор"]
    assert norm(found) == norm(["Договор поставки 15.docx", "договор_аренды.pdf"])


def test_smart_search_fallback_when_llm_keywords_find_nothing(docs_dir, fake_llm):
    fake_llm.reply('["питомец"]')            # модель «перемудрила»
    _, found, debug = main.smart_search("найди кота", docs_dir=docs_dir, llm=fake_llm)
    assert norm(found) == ["фото/кот.jpg"]   # нашли по словам из самого запроса
    assert "fallback" in debug


def test_smart_search_empty_archive(empty_docs_dir, fake_llm):
    assert main.smart_search("что угодно", docs_dir=empty_docs_dir, llm=fake_llm) == ([], [], "Архив пуст")


# ------------------------------------------------------------
# generate_final_answer: проверяем промпт, а не текст ответа
# ------------------------------------------------------------
def test_final_answer_prompt_lists_found_files(fake_llm):
    fake_llm.reply("Нашёл 1 файл 🎉")
    answer = main.generate_final_answer("найди план", ["план.txt"], ["план.txt"], llm=fake_llm)

    assert answer == "Нашёл 1 файл 🎉"
    assert "- план.txt" in fake_llm.calls[0]["user"]


# TODO:
#  * analyze_query_with_ai: модель вернула '[1, 2]' (не строки) — что произойдёт в smart_search?
#  * analyze_query_with_ai: модель вернула '[["отчет"]]' (вложенный список);
#  * generate_final_answer: ветка «ничего не найдено» и ветка «фильтр»;
#  * smart_search: сложный запрос, который детерминированный фильтр не понял -> ИИ-фильтр.
