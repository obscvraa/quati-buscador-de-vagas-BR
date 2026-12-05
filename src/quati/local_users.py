from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID, uuid4

from quati.domain.job import clean_text

BROWSERS = ("Padrão do sistema", "Firefox", "Edge")


@dataclass(frozen=True, slots=True)
class LocalUser:
    id: str
    name: str
    browser: str


DEFAULT_USER = LocalUser("default", "Usuário padrão", BROWSERS[0])
BROWSER_IDS = dict(zip(BROWSERS, ("default", "firefox", "edge"), strict=True))


def base_database_path() -> Path:
    configured = os.environ.get("QUATI_DB") or os.environ.get("JOBHUNTER_DB")
    if configured:
        return Path(configured).resolve()
    current = Path("data/quati.sqlite3")
    legacy = Path("data/jobhunterbr.sqlite3")
    return (legacy if legacy.exists() and not current.exists() else current).resolve()



def user_directory(root: Path, user_id: str) -> Path:
    if user_id == "default":
        return root
    if UUID(user_id).hex != user_id:
        raise ValueError("Identificador de usuário inválido.")
    parent = root / "users"
    path = parent / user_id
    if root.is_symlink() or parent.is_symlink() or path.is_symlink():
        raise ValueError("Diretório de usuário inválido.")
    return path


def list_users(root: Path) -> tuple[LocalUser, ...]:
    users = [DEFAULT_USER]
    parent = root / "users"
    if parent.is_symlink():
        raise ValueError("Diretório de usuários inválido.")
    if not parent.is_dir():
        return tuple(users)
    for directory in sorted(parent.iterdir()):
        try:
            path = user_directory(root, directory.name) / "user.json"
            if path.is_symlink() or not path.is_file() or path.stat().st_size > 4096:
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
            name = clean_text(data["name"], max_length=100)
            browser = data["browser"]
            if name and browser in BROWSERS:
                users.append(LocalUser(directory.name, name, browser))
        except (OSError, ValueError, TypeError, KeyError):
            continue
    return tuple(users)


def create_user(root: Path, name: str, browser: str) -> LocalUser:
    name = clean_text(name, max_length=100)
    if not name or browser not in BROWSERS:
        raise ValueError("Informe o nome e selecione um navegador válido.")
    if any(user.name.casefold() == name.casefold() for user in list_users(root)):
        raise ValueError("Já existe um usuário com esse nome.")
    user = LocalUser(uuid4().hex, name, browser)
    path = user_directory(root, user.id)
    path.mkdir(parents=True, mode=0o700, exist_ok=False)
    (path / "user.json").write_text(
        json.dumps({"name": name, "browser": browser}, ensure_ascii=False), encoding="utf-8"
    )
    (path / "setup.pending").touch()
    return user



def resolve_launch_user(root: Path, user_id: str, browser: str) -> LocalUser | None:
    if browser not in BROWSER_IDS.values():
        return None
    user = next((item for item in list_users(root) if item.id == user_id), None)
    if user is None:
        return None
    label = next(label for label, value in BROWSER_IDS.items() if value == browser)
    return LocalUser(user.id, user.name, label)
