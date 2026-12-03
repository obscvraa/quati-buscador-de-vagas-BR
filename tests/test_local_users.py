from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from quati.local_users import create_user, list_users, user_directory
from quati.security import EncryptedJSONVault

ROOT = Path(__file__).resolve().parents[1]


def test_local_users_have_independent_directories(tmp_path):
    first = create_user(tmp_path, "Pessoa A", "Firefox")
    second = create_user(tmp_path, "Pessoa B", "Edge")
    assert [user.name for user in list_users(tmp_path)] == [
        "Usuário padrão",
        *[user.name for user in sorted((first, second), key=lambda user: user.id)],
    ]
    first_dir = user_directory(tmp_path, first.id)
    second_dir = user_directory(tmp_path, second.id)
    assert first_dir != second_dir
    EncryptedJSONVault(first_dir / "candidate-profile.enc").save({"name": "A"}, "test-a")
    assert not (second_dir / "candidate-profile.enc").exists()
    assert first.browser == "Firefox"
    assert second.browser == "Edge"
    with pytest.raises(ValueError):
        create_user(tmp_path, "pessoa a", "Firefox")
    with pytest.raises(ValueError):
        user_directory(tmp_path, "../escape")


def test_new_user_onboarding_and_password_are_independent(tmp_path, monkeypatch):
    monkeypatch.setenv("QUATI_DB", str(tmp_path / "default.sqlite3"))
    app = AppTest.from_file(ROOT / "app.py").run(timeout=20)
    next(box for box in app.selectbox if box.label == "Usuário").select("new")
    app.run(timeout=20)
    next(
        field for field in app.text_input if field.label == "Nome do usuário"
    ).set_value("Pessoa A")
    next(box for box in app.selectbox if box.label == "Navegador preferido").select("Firefox")
    next(field for field in app.text_input if field.label == "Senha").set_value("test-a")
    next(button for button in app.button if button.label == "Entrar").click()
    app.run(timeout=20)
    assert not app.exception
    assert app.session_state["local_session_started"]
    assert app.session_state["local_user_name"] == "Pessoa A"
    assert any(item.value == "Configuração inicial" for item in app.subheader)
    user_id = app.session_state["local_user_id"]
    directory = user_directory(tmp_path, user_id)
    assert (directory / "quati.sqlite3").exists()
    assert not (tmp_path / "default.sqlite3").exists()
    assert (directory / "session-check.enc").exists()
    assert not (directory / "device.key").exists()
    next(
        button for button in app.button if button.label == "Concluir ou pular configuração"
    ).click()
    app.run(timeout=20)
    assert not (directory / "setup.pending").exists()
    next(button for button in app.button if button.label == "Bloquear").click()
    app.run(timeout=20)
    next(box for box in app.selectbox if box.label == "Usuário").select(user_id)
    app.run(timeout=20)
    next(field for field in app.text_input if field.label == "Senha").set_value("wrong")
    next(button for button in app.button if button.label == "Entrar").click()
    app.run(timeout=20)
    assert not app.session_state["local_session_started"]
    assert app.error


def test_second_user_can_login_without_password(tmp_path, monkeypatch):
    monkeypatch.setenv("QUATI_DB", str(tmp_path / "default.sqlite3"))
    user = create_user(tmp_path, "Pessoa B", "Edge")
    app = AppTest.from_file(ROOT / "app.py").run(timeout=20)
    next(box for box in app.selectbox if box.label == "Usuário").select(user.id)
    app.run(timeout=20)
    next(button for button in app.button if button.label == "Entrar").click()
    app.run(timeout=20)
    assert not app.exception
    assert app.session_state["local_user_id"] == user.id
    directory = user_directory(tmp_path, user.id)
    assert (directory / "device.key").is_file()
    next(button for button in app.button if button.label == "Bloquear").click()
    app.run(timeout=20)
    next(box for box in app.selectbox if box.label == "Usuário").select(user.id)
    app.run(timeout=20)
    next(button for button in app.button if button.label == "Entrar").click()
    app.run(timeout=20)
    assert not app.exception
    assert app.session_state["local_session_started"]
    assert app.session_state["local_user_browser"] == "Edge"
