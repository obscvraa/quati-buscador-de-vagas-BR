from __future__ import annotations

import base64
import json
import os
import secrets
import stat
import tempfile
from pathlib import Path
from threading import Lock

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

_SALT_BYTES = 16
_LEGACY_KDF_ITERATIONS = 600_000
_VAULT_V2_MAGIC = b"QUATI\x00\x02\x00"
_ARGON2_ITERATIONS = 3
_ARGON2_LANES = 4
_ARGON2_MEMORY_KIB = 64 * 1024
_DEVICE_SECRET_LOCK = Lock()
_DEVICE_KEY_BYTES = 64


def validate_local_passphrase(passphrase: str) -> None:
    if not isinstance(passphrase, str) or not 1 <= len(passphrase) <= 1_024:
        raise ValueError("Use uma senha local com até 1.024 caracteres.")


class DeviceSecretStore:
    """Chave local aleatória; não depende de um serviço de credenciais."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def _read(self) -> str:
        if self.path.is_symlink():
            raise ValueError("A chave local não pode ser um link.")
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        with os.fdopen(os.open(self.path, flags), "rb") as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode):
                raise ValueError("Arquivo de chave local inválido.")
            if os.name != "nt" and info.st_mode & 0o077:
                raise ValueError("A chave local deve ter permissões 0600.")
            data = handle.read(_DEVICE_KEY_BYTES + 1)
        if len(data) != _DEVICE_KEY_BYTES or not all(
            byte in b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
            for byte in data
        ):
            raise ValueError("Arquivo de chave local inválido.")
        return data.decode("ascii")

    def get_or_create(self, *, create: bool = True) -> str:
        try:
            with _DEVICE_SECRET_LOCK:
                try:
                    return self._read()
                except FileNotFoundError:
                    if not create:
                        raise ValueError(
                            "Existem cofres privados, mas a chave local está ausente. "
                            "Informe a senha original ou migre a chave da versão anterior."
                        ) from None
                self.path.parent.mkdir(parents=True, exist_ok=True)
                descriptor, name = tempfile.mkstemp(
                    prefix=".device-key-", suffix=".tmp", dir=self.path.parent
                )
                temporary = Path(name)
                try:
                    with os.fdopen(descriptor, "wb") as handle:
                        handle.write(secrets.token_urlsafe(48).encode("ascii"))
                        handle.flush()
                        os.fsync(handle.fileno())
                    try:
                        os.link(temporary, self.path)
                    except FileExistsError:
                        # Outro processo já publicou uma chave completa.
                        pass
                    return self._read()
                finally:
                    temporary.unlink(missing_ok=True)
        except OSError as exc:
            raise ValueError("Não foi possível acessar a chave local.") from exc

    def delete(self) -> None:
        """Remove a chave local sem criar outra."""
        try:
            with _DEVICE_SECRET_LOCK:
                self.path.unlink(missing_ok=True)
        except OSError as exc:
            raise ValueError("Não foi possível remover a chave local.") from exc


class EncryptedJSONVault:
    """Arquivo JSON cifrado com gravação atômica e senha não persistida."""

    def __init__(self, path: Path, *, max_ciphertext_bytes: int = 80 * 1024 * 1024) -> None:
        self.path = path
        self.max_ciphertext_bytes = max_ciphertext_bytes

    def exists(self) -> bool:
        return self.path.is_file()

    def uses_current_format(self) -> bool:
        if not self.exists():
            return False
        with self.path.open("rb") as handle:
            return handle.read(len(_VAULT_V2_MAGIC)) == _VAULT_V2_MAGIC

    def save(self, value: object, passphrase: str) -> None:
        validate_local_passphrase(passphrase)
        payload = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(payload) > self.max_ciphertext_bytes:
            raise ValueError("O cofre local excedeu o limite permitido.")
        salt = os.urandom(_SALT_BYTES)
        encrypted = _VAULT_V2_MAGIC + salt + self._fernet(passphrase, salt).encrypt(payload)
        if len(encrypted) > self.max_ciphertext_bytes:
            raise ValueError("O cofre local excedeu o limite permitido.")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{self.path.name}.", suffix=".tmp", dir=self.path.parent
        )
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(encrypted)
                handle.flush()
                os.fsync(handle.fileno())
            if os.name != "nt":
                temporary.chmod(0o600)
            os.replace(temporary, self.path)
        finally:
            temporary.unlink(missing_ok=True)

    def load(self, passphrase: str) -> object:
        validate_local_passphrase(passphrase)
        try:
            size = self.path.stat().st_size
        except FileNotFoundError as exc:
            raise ValueError("Cofre local ainda não foi criado.") from exc
        if size <= _SALT_BYTES or size > self.max_ciphertext_bytes:
            raise ValueError("Cofre local inválido.")
        with self.path.open("rb") as handle:
            payload = handle.read(self.max_ciphertext_bytes + 1)
        if len(payload) != size or len(payload) > self.max_ciphertext_bytes:
            raise ValueError("Cofre local inválido.")
        try:
            if payload.startswith(_VAULT_V2_MAGIC):
                salt_start = len(_VAULT_V2_MAGIC)
                token_start = salt_start + _SALT_BYTES
                if len(payload) <= token_start:
                    raise ValueError("Cofre local inválido.")
                clear = self._fernet(
                    passphrase, payload[salt_start:token_start]
                ).decrypt(payload[token_start:])
            else:
                clear = self._legacy_fernet(
                    passphrase, payload[:_SALT_BYTES]
                ).decrypt(payload[_SALT_BYTES:])
            return json.loads(clear)
        except (InvalidToken, json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ValueError("Senha local incorreta ou cofre inválido.") from exc

    @staticmethod
    def _fernet(passphrase: str, salt: bytes) -> Fernet:
        derived = Argon2id(
            salt=salt,
            length=32,
            iterations=_ARGON2_ITERATIONS,
            lanes=_ARGON2_LANES,
            memory_cost=_ARGON2_MEMORY_KIB,
            ad=_VAULT_V2_MAGIC,
        ).derive(passphrase.encode("utf-8"))
        return Fernet(base64.urlsafe_b64encode(derived))

    @staticmethod
    def _legacy_fernet(passphrase: str, salt: bytes) -> Fernet:
        derived = PBKDF2HMAC(
            algorithm=hashes.SHA256(),
            length=32,
            salt=salt,
            iterations=_LEGACY_KDF_ITERATIONS,
        ).derive(passphrase.encode("utf-8"))
        return Fernet(base64.urlsafe_b64encode(derived))
