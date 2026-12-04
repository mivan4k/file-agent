"""
Общие фикстуры для всех тестов.

Функции поиска в main.py получают зависимости через параметры:
    smart_search(query, docs_dir=..., llm=...)
Поэтому фикстуры здесь просто ГОТОВЯТ объекты (папку с файлами, заглушку LLM),
а тест сам передаёт их в функцию. Никаких подмен глобальных переменных.
"""
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).resolve().parent / "fixtures"

sys.path.insert(0, str(ROOT))

import main  # noqa: E402


# ------------------------------------------------------------
# Маркер llm: тесты с настоящим GigaChat запускаются только явно
# ------------------------------------------------------------
def pytest_addoption(parser):
    parser.addoption(
        "--run-llm", action="store_true", default=False,
        help="Запустить тесты, которые ходят в настоящий GigaChat (нужны ключи)",
    )


def pytest_collection_modifyitems(config, items):
    if config.getoption("--run-llm"):
        return
    skip_llm = pytest.mark.skip(reason="нужен флаг --run-llm и настоящие ключи GigaChat")
    for item in items:
        if "llm" in item.keywords:
            item.add_marker(skip_llm)


# ------------------------------------------------------------
# Страховка: если тест забыл передать llm=..., он не уйдёт в сеть
# ------------------------------------------------------------
class _NoNetworkClient:
    class chat:  # noqa: N801 — повторяем форму client.chat.create(...)
        @staticmethod
        def create(*args, **kwargs):
            raise RuntimeError(
                "Тест попытался вызвать настоящий GigaChat. "
                "Передайте в функцию llm=fake_llm или пометьте тест @pytest.mark.llm"
            )


@pytest.fixture(autouse=True)
def _block_real_gigachat(request, monkeypatch):
    if "llm" not in request.keywords:
        monkeypatch.setattr(main, "get_client", lambda: _NoNetworkClient())


# ------------------------------------------------------------
# Заглушка LLM
# ------------------------------------------------------------
class FakeLLM:
    """
    Подставляется вместо GigaChat: main.smart_search(q, llm=fake_llm).
    Имеет ту же сигнатуру, что и main.call_gigachat.

    Ответы задаются заранее:
        fake_llm.reply('["отчет"]')           # вернёт строку
        fake_llm.reply(TimeoutError("boom"))  # бросит исключение

    Все вызовы сохраняются в fake_llm.calls — по ним можно проверить промпты.
    """

    def __init__(self):
        self._responses = []
        self.calls = []
        self.unexpected_calls = 0

    def reply(self, *responses):
        self._responses.extend(responses)
        return self

    def __call__(self, system_prompt, user_prompt, temperature=0.3):
        self.calls.append({"system": system_prompt, "user": user_prompt, "temperature": temperature})
        if not self._responses:
            # Не бросаем исключение: main.py часто ловит все Exception,
            # и тест бы «молча» прошёл. Запоминаем и падаем в teardown.
            self.unexpected_calls += 1
            return ""
        response = self._responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        return response


@pytest.fixture
def fake_llm():
    fake = FakeLLM()
    yield fake
    assert fake.unexpected_calls == 0, (
        f"LLM вызван {fake.unexpected_calls} раз(а) без заготовленного ответа — "
        "добавьте fake_llm.reply(...) или проверьте, что вызов вообще нужен"
    )


# ------------------------------------------------------------
# Файловый архив
# ------------------------------------------------------------
@pytest.fixture
def docs_dir(tmp_path):
    """Свежая копия tests/fixtures/archive во временной папке. Передавайте её как docs_dir=..."""
    target = tmp_path / "my_documents"
    shutil.copytree(FIXTURES / "archive", target)
    return target


@pytest.fixture
def empty_docs_dir(tmp_path):
    target = tmp_path / "my_documents"
    target.mkdir()
    return target
