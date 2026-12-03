import json
import os

import pytest

from quati.security import DeviceSecretStore, EncryptedJSONVault, validate_local_passphrase


def test_device_secret_persists_locally(tmp_path) -> None:
    path = tmp_path / "device.key"
    first = DeviceSecretStore(path).get_or_create()
    assert first == DeviceSecretStore(path).get_or_create()
    assert len(first) == 64
    assert path.read_text(encoding="ascii") == first
    if os.name != "nt":
        assert path.stat().st_mode & 0o777 == 0o600


def test_device_secret_can_be_deleted_without_creating_another(tmp_path) -> None:
    path = tmp_path / "device.key"
    store = DeviceSecretStore(path)
    store.get_or_create()
    store.delete()
    store.delete()
    assert not path.exists()


def test_missing_device_secret_is_not_created_for_existing_vaults(tmp_path) -> None:
    path = tmp_path / "device.key"
    with pytest.raises(ValueError, match="chave local está ausente"):
        DeviceSecretStore(path).get_or_create(create=False)
    assert not path.exists()


def test_invalid_device_secret_is_not_overwritten(tmp_path) -> None:
    path = tmp_path / "device.key"
    path.write_bytes(b"invalid")
    if os.name != "nt":
        path.chmod(0o600)
    with pytest.raises(ValueError, match="inválido"):
        DeviceSecretStore(path).get_or_create()
    assert path.read_bytes() == b"invalid"


def test_new_vaults_use_versioned_argon2id_format(tmp_path) -> None:
    path = tmp_path / "profile.enc"
    vault = EncryptedJSONVault(path)

    vault.save({"name": "Ana"}, "senha-local-segura")

    assert path.read_bytes().startswith(b"QUATI\x00\x02\x00")
    assert vault.load("senha-local-segura") == {"name": "Ana"}


def test_local_passphrase_has_no_minimum_length() -> None:
    validate_local_passphrase("x")

    with pytest.raises(ValueError):
        validate_local_passphrase("")


def test_legacy_pbkdf2_vault_remains_readable(tmp_path) -> None:
    path = tmp_path / "legacy.enc"
    vault = EncryptedJSONVault(path)
    salt = bytes(range(16))
    payload = json.dumps({"legacy": True}).encode("utf-8")
    path.write_bytes(salt + vault._legacy_fernet("senha-local-segura", salt).encrypt(payload))

    assert vault.load("senha-local-segura") == {"legacy": True}
