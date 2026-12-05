from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from quati.launcher import finalize_selection
from quati.local_users import create_user, list_users, resolve_launch_user

ROOT = Path(__file__).resolve().parents[1]


def test_existing_user_browser_selection(tmp_path):
    user = create_user(tmp_path, "Pessoa A", "Firefox")
    assert finalize_selection(tmp_path, user.id, "", "Edge") == (user.id, "edge")
    assert len(list_users(tmp_path)) == 2
    selection = resolve_launch_user(tmp_path, user.id, "edge")
    assert selection is not None
    assert selection.name == "Pessoa A"
    assert selection.browser == "Edge"


def test_new_user_is_created_before_browser(tmp_path):
    user_id, browser = finalize_selection(tmp_path, "new", "Pessoa B", "Edge")
    assert browser == "edge"
    assert (tmp_path / "users" / user_id / "setup.pending").is_file()
    assert not (tmp_path / "users" / user_id / "device.key").exists()
    assert resolve_launch_user(tmp_path, user_id, browser).browser == "Edge"


@pytest.mark.parametrize("user_id,browser", [("../escape", "edge"), ("default", "invalid")])
def test_invalid_launch_selection(tmp_path, user_id, browser):
    assert resolve_launch_user(tmp_path, user_id, browser) is None


def test_app_uses_preselected_user_and_browser(tmp_path, monkeypatch):
    monkeypatch.setenv("QUATI_DB", str(tmp_path / "default.sqlite3"))
    user_id, browser = finalize_selection(tmp_path, "new", "Pessoa B", "Edge")
    app = AppTest.from_file(ROOT / "app.py")
    app.query_params["quati_user"] = user_id
    app.query_params["quati_browser"] = browser
    app.run(timeout=20)
    assert not app.exception
    assert not any(box.label == "Usuário" for box in app.selectbox)
    assert any(item.value == "Usuário: Pessoa B" for item in app.text)
    assert any("Navegador selecionado: Edge" in item.value for item in app.caption)
    next(button for button in app.button if button.label == "Entrar").click()
    app.run(timeout=20)
    assert not app.exception
    assert app.session_state["local_session_started"]
    assert app.session_state["local_user_id"] == user_id
    assert app.session_state["local_user_browser"] == "Edge"
    assert not (tmp_path / "default.sqlite3").exists()
    assert (tmp_path / "users" / user_id / "quati.sqlite3").exists()


def test_initializers_select_before_starting_server():
    linux = (ROOT / "scripts/launch-linux.sh").read_text()
    windows = (ROOT / "scripts/launch-windows.ps1").read_text()
    assert linux.index("-m quati.launcher") < linux.index("nohup setsid")
    assert windows.index('"quati.launcher"') < windows.index("$listeners =")
    assert "quati_user=" in linux and "quati_user=" in windows
    assert "headless = true" in (ROOT / ".streamlit/config.toml").read_text()
