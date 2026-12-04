"""
Уровень 4. UI через streamlit.testing (AppTest) — запуск main.py «как в браузере», но без браузера.

Медленнее остальных тестов, поэтому здесь только сценарии, которые нельзя проверить иначе:
поведение админ-панели целиком.
"""
import pytest
from streamlit.testing.v1 import AppTest

import main

pytestmark = pytest.mark.ui

APP = str(main.__file__)


@pytest.fixture
def app(empty_docs_dir, monkeypatch):
    def _run(admin_1="test-admin-1", admin_2="test-admin-2"):
        # UI — единственное место, где приложение читает настройки целиком, поэтому задаём их здесь.
        monkeypatch.setenv("GIGACHAT_CLIENT_ID", "test-client-id")
        monkeypatch.setenv("GIGACHAT_CLIENT_SECRET", "test-client-secret")
        monkeypatch.setenv("ADMIN_PASSWORD_1", admin_1)
        monkeypatch.setenv("ADMIN_PASSWORD_2", admin_2)
        # AppTest исполняет main.py заново в текущей папке: уходим в tmp, чтобы
        # не создать my_documents в репозитории и не подхватить чужой config.env.
        monkeypatch.chdir(empty_docs_dir.parent)
        at = AppTest.from_file(APP, default_timeout=30)
        at.run()
        assert not at.exception
        return at
    return _run


def test_app_without_keys_shows_error(empty_docs_dir, monkeypatch):
    monkeypatch.delenv("GIGACHAT_CLIENT_ID", raising=False)
    monkeypatch.delenv("GIGACHAT_CLIENT_SECRET", raising=False)
    monkeypatch.chdir(empty_docs_dir.parent)

    at = AppTest.from_file(APP, default_timeout=30).run()

    assert not at.exception
    assert "Ключи GigaChat не найдены" in at.error[0].value


def login(at, password):
    at.sidebar.text_input[0].input(password)
    at.sidebar.button[0].click()
    at.run()
    return at


def test_admin_login_with_correct_password(app):
    at = login(app(), "test-admin-1")
    assert at.session_state.is_admin is True


def test_admin_login_with_wrong_password(app):
    at = login(app(), "неверный")
    assert at.session_state.is_admin is False
    assert "Неверный пароль" in at.sidebar.error[0].value


@pytest.mark.xfail(strict=True, reason="БЕЗОПАСНОСТЬ: если пароли не заданы, вход с пустым паролем даёт права админа")
def test_empty_password_never_grants_admin(app):
    at = login(app(admin_1="", admin_2=""), "")
    assert at.session_state.is_admin is False


# TODO: после входа виден загрузчик файлов; кнопка «Выйти» сбрасывает is_admin.
