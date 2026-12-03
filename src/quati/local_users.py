from __future__ import annotations

import json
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
