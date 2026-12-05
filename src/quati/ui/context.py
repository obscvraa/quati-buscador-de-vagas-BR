from __future__ import annotations

import os
from pathlib import Path

import streamlit as st

from quati.config import (
    AIConfigurationVault,
    JobSourceConfiguration,
    JobSourceConfigurationVault,
    Settings,
)
from quati.local_users import (
    BROWSERS,
    base_database_path,
    create_user,
    list_users,
    resolve_launch_user,
    user_directory,
)
from quati.plugins import build_plugins
from quati.profile import ProfileVault
from quati.resumes import ResumeVault
from quati.security import DeviceSecretStore, EncryptedJSONVault, validate_local_passphrase
from quati.storage import SQLiteJobRepository

_VAULT_LABELS = {
    "profile": "Perfil",
    "resumes": "Currículos",
    "ai": "Inteligência artificial",
    "sources": "Fontes públicas",
}


def database_path() -> Path:
    base = base_database_path()
    selected = st.session_state.get("local_user_id", "default")
    return base if selected == "default" else (
        user_directory(base.parent, selected) / "quati.sqlite3"
    )


def session_verifier() -> EncryptedJSONVault:
    return EncryptedJSONVault(database_path().parent / "session-check.enc")


def render_initial_setup() -> None:
    pending = database_path().parent / "setup.pending"
    if not pending.is_file():
        return
    with st.container(border=True):
        st.subheader("Configuração inicial")
        browser = st.session_state.get("local_user_browser", BROWSERS[0])
        st.caption(f"Navegador selecionado: {browser}.")
        st.write("Configure apenas o que precisar. Você pode voltar a estas opções depois.")
        st.page_link("app_pages/profile.py", label="Preencher perfil ou importar PDF/DOCX")
        st.page_link("app_pages/resumes.py", label="Adicionar currículo")
        st.page_link("app_pages/ai_settings.py", label="Escolher IA, modelo e API")
        st.page_link("app_pages/job_sources.py", label="Configurar Adzuna")
        if st.button("Concluir ou pular configuração"):
            pending.unlink(missing_ok=True)
            st.rerun()


@st.cache_resource
def _repository(path: str) -> SQLiteJobRepository:
    return SQLiteJobRepository(path)


def get_plugins() -> dict[str, object]:
    return build_plugins(get_job_source_configuration())


def get_repository() -> SQLiteJobRepository:
    return _repository(str(database_path()))


def profile_vault() -> ProfileVault:
    return ProfileVault(database_path().parent / "candidate-profile.enc")


def resume_vault() -> ResumeVault:
    return ResumeVault(database_path().parent / "candidate-resumes.enc")


def ai_configuration_vault() -> AIConfigurationVault:
    return AIConfigurationVault(database_path().parent / "ai-configuration.enc")


def job_source_configuration_vault() -> JobSourceConfigurationVault:
    return JobSourceConfigurationVault(database_path().parent / "job-source-configuration.enc")


def get_job_source_configuration() -> JobSourceConfiguration:
    local = st.session_state.get("job_source_configuration")
    if isinstance(local, JobSourceConfiguration):
        return local
    if st.session_state.get("local_user_id", "default") != "default":
        return JobSourceConfiguration()
    settings = Settings()
    return JobSourceConfiguration(
        adzuna_app_id=(
            settings.adzuna_app_id.get_secret_value() if settings.adzuna_app_id else ""
        ),
        adzuna_app_key=(
            settings.adzuna_app_key.get_secret_value() if settings.adzuna_app_key else ""
        ),
    )


def get_ai_settings() -> Settings:
    configuration = st.session_state.get("ai_configuration")
    if configuration is not None:
        return configuration.to_settings()
    if st.session_state.get("local_user_id", "default") != "default":
        return Settings(ai_provider="none", _env_file=None)
    return Settings()


def initialize_session() -> None:
    st.session_state.setdefault("candidate_profile", None)
    st.session_state.setdefault("resume_library", None)
    st.session_state.setdefault("application_bundle", None)
    st.session_state.setdefault("ai_configuration", None)
    st.session_state.setdefault("job_source_configuration", None)
    st.session_state.setdefault("assistant_messages", [])
    st.session_state.setdefault("flash_message", None)
    st.session_state.setdefault("local_session_started", False)
    st.session_state.setdefault("vault_passphrases", {})
    st.session_state.setdefault("local_protection_mode", "")


def vault_passphrase(vault_name: str) -> str:
    if vault_name not in _VAULT_LABELS:
        raise ValueError("Cofre local inválido.")
    passphrase = st.session_state.get("vault_passphrases", {}).get(vault_name)
    if not st.session_state.get("local_session_started") or not passphrase:
        raise ValueError("Inicie a sessão local para acessar dados cifrados.")
    return passphrase


def start_local_session(
    primary_passphrase: str,
) -> None:
    vaults = {
        "profile": profile_vault(),
        "resumes": resume_vault(),
        "ai": ai_configuration_vault(),
        "sources": job_source_configuration_vault(),
    }
    verifier = session_verifier()
    if primary_passphrase:
        validate_local_passphrase(primary_passphrase)
        primary = primary_passphrase
        mode = "Senha da sessão"
    else:
        primary = DeviceSecretStore(database_path().parent / "device.key").get_or_create(
            create=not verifier.exists() and not any(vault.exists() for vault in vaults.values())
        )
        mode = "Sem senha — chave local"

    if verifier.exists():
        verifier.load(primary)

    configured = {name: primary for name in _VAULT_LABELS}
    loaded: dict[str, object] = {
        "profile": None,
        "resumes": [],
        "ai": None,
        "sources": None,
    }
    for name, vault in vaults.items():
        if not vault.exists():
            continue
        try:
            loaded[name] = vault.load(configured[name])
            if not vault.uses_current_format():
                vault.save(loaded[name], primary)
        except ValueError as exc:
            label = _VAULT_LABELS[name]
            raise ValueError(f"Não foi possível abrir {label}: {exc}") from exc

    if not verifier.exists():
        verifier.save({"version": 1}, primary)

    st.session_state["candidate_profile"] = loaded["profile"]
    st.session_state["resume_library"] = loaded["resumes"]
    st.session_state["ai_configuration"] = loaded["ai"]
    st.session_state["job_source_configuration"] = loaded["sources"]
    st.session_state["application_bundle"] = None
    st.session_state["assistant_messages"] = []
    st.session_state["vault_passphrases"] = configured
    st.session_state["local_protection_mode"] = mode
    st.session_state["local_session_started"] = True


def end_local_session() -> None:
    for key in tuple(st.session_state):
        st.session_state.pop(key, None)
    initialize_session()


def shutdown_request_path() -> Path:
    configured = os.environ.get("QUATI_SHUTDOWN_REQUEST")
    path = (
        Path(configured).resolve() if configured
        else base_database_path().parent / "shutdown.request"
    )
    allowed_directories = {base_database_path().parent, Path("data").resolve()}
    if path.parent not in allowed_directories:
        raise ValueError("O pedido de encerramento não passou na validação de caminho.")
    return path


def request_app_shutdown() -> None:
    """Pede ao iniciador local que encerre toda a árvore de processos do app."""
    path = shutdown_request_path()
    if path.parent.is_symlink() or path.is_symlink():
        raise ValueError("O arquivo de encerramento não pode ser um link.")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("shutdown\n", encoding="ascii")


def reset_local_account(*, secret_store: DeviceSecretStore | None = None) -> None:
    """Apaga somente os arquivos locais conhecidos e fecha o banco antes da remoção."""
    store = secret_store or DeviceSecretStore(database_path().parent / "device.key")
    database = database_path()
    data_directory = database.parent
    paths = (
        database,
        Path(f"{database}-wal"),
        Path(f"{database}-shm"),
        data_directory / "candidate-profile.enc",
        data_directory / "candidate-resumes.enc",
        data_directory / "ai-configuration.enc",
        data_directory / "job-source-configuration.enc",
        data_directory / "session-check.enc",
    )
    if any(path.parent != data_directory or path.is_symlink() for path in paths):
        raise ValueError("Os arquivos locais não passaram na validação de caminho.")

    store.delete()
    try:
        get_repository().close()
    finally:
        _repository.clear(str(database))
    for path in paths:
        path.unlink(missing_ok=True)


def reset_private_vaults(*, secret_store: DeviceSecretStore | None = None) -> None:
    """Recomeça os dados privados sem apagar vagas públicas nem histórico."""
    store = secret_store or DeviceSecretStore(database_path().parent / "device.key")
    data_directory = database_path().parent
    paths = (
        data_directory / "candidate-profile.enc",
        data_directory / "candidate-resumes.enc",
        data_directory / "ai-configuration.enc",
        data_directory / "job-source-configuration.enc",
        data_directory / "session-check.enc",
    )
    if any(path.parent != data_directory or path.is_symlink() for path in paths):
        raise ValueError("Os cofres locais não passaram na validação de caminho.")
    store.delete()
    for path in paths:
        path.unlink(missing_ok=True)
    end_local_session()


def render_local_session_gate() -> bool:
    if st.session_state.get("local_session_started"):
        with st.sidebar:
            with st.container(key="session_controls", gap="xsmall"):
                st.caption(st.session_state.get("local_user_name", "Usuário padrão"))
                st.caption(st.session_state.get("local_protection_mode", "Sessão local"))
                with st.container(
                    horizontal=True,
                    horizontal_alignment="distribute",
                    gap="xsmall",
                ):
                    if st.button("Bloquear", icon=":material/lock:"):
                        end_local_session()
                        st.rerun()
                    if st.button(
                        "Encerrar",
                        type="primary",
                        icon=":material/power_settings_new:",
                        key="shutdown_app",
                        help="Fecha o servidor local e libera a porta do aplicativo.",
                    ):
                        try:
                            request_app_shutdown()
                            end_local_session()
                            st.info("Encerrando o Q.U.A.T.I.…")
                            st.stop()
                        except (OSError, ValueError) as exc:
                            st.error(f"Não foi possível encerrar: {exc}")
        return True

    asset_dir = Path(__file__).parents[1] / "assets"
    st.html(
        """
        <style>
        [data-testid="stMain"] { overflow: auto; }
        [data-testid="stMainBlockContainer"] { padding: 0 !important; max-width: none; }
        .st-key-access_viewport {
            position: fixed;
            inset: 0;
            z-index: 999998;
            display: flex;
            align-items: center;
            justify-content: center;
            overflow: auto;
            padding: .75rem;
            background:
                radial-gradient(circle at 50% 42%, rgba(255, 23, 56, .08), transparent 28rem),
                #060807;
        }
        .st-key-access_viewport [data-testid="stVerticalBlock"] {
            align-items: center;
        }
        .quati-access-copy {
            margin: -.2rem 0 .25rem;
            text-align: center;
            font-family: var(--font-monospace);
            line-height: 1.25;
        }
        .quati-access-copy strong {
            display: block;
            color: rgba(246, 248, 246, .82);
            font-size: .70rem;
            letter-spacing: .11em;
        }
        .quati-access-copy small {
            display: block;
            margin-top: .18rem;
            color: rgba(246, 248, 246, .56);
            font-size: .65rem;
            letter-spacing: .025em;
        }
        .st-key-profile_gate [data-testid="stCaptionContainer"] {
            font-size: .64rem;
            color: rgba(246, 248, 246, .58);
            text-align: center;
        }
        .st-key-profile_gate [data-testid="stImage"] {
            width: 300px !important;
            max-width: 86vw;
        }
        .st-key-profile_gate [data-testid="stImage"] img {
            width: 300px;
            max-width: 86vw;
            height: auto;
        }
        @media (max-height: 760px) {
            .st-key-profile_gate { padding-block: .55rem; }
            .st-key-profile_gate [data-testid="stImage"] img { max-height: 265px; width: auto; }
        }
        </style>
        """
    )
    gate = st.container(
        key="access_viewport",
        horizontal_alignment="center",
        vertical_alignment="center",
        gap=None,
    )
    with gate.container(
        width=470,
        horizontal_alignment="center",
        key="profile_gate",
        gap="xsmall",
    ):
        st.image(str(asset_dir / "quati-inicio-scan.gif"))
        users = {user.id: user for user in list_users(base_database_path().parent)}
        requested_user = st.query_params.get("quati_user", "")
        requested_browser = st.query_params.get("quati_browser", "")
        launch_user = resolve_launch_user(
            base_database_path().parent, requested_user, requested_browser
        ) if requested_user else None
        if launch_user is not None:
            selected = launch_user.id
            st.text(f"Usuário: {launch_user.name}")
            st.caption(f"Navegador selecionado: {launch_user.browser}")
        else:
            if requested_user:
                st.warning("Seleção do inicializador inválida. Escolha o usuário novamente.")
            selected = st.selectbox(
                "Usuário",
                [*users, "new"],
                format_func=lambda value: "Novo usuário" if value == "new" else users[value].name,
            )
        new_user = selected == "new"
        st.session_state["local_user_id"] = "default" if new_user else selected
        existing = {
            "profile": profile_vault().exists(),
            "resumes": resume_vault().exists(),
            "ai": ai_configuration_vault().exists(),
            "sources": job_source_configuration_vault().exists(),
            "session": session_verifier().exists(),
        } if not new_user else {}
        if not new_user and launch_user is None:
            st.caption(f"Navegador preferido: {users[selected].browser}")
        st.html(
            """
            <div class="quati-access-copy">
                <strong>SENHA (OPCIONAL)</strong>
                <small>Deixe vazio para entrar sem senha</small>
            </div>
            """
        )
        if st.session_state.pop("private_vaults_reset", False):
            st.success("Perfil privado redefinido. As vagas e o histórico foram preservados.")
        with st.form("local_session_start", clear_on_submit=True, border=False):
            name = ""
            browser = BROWSERS[0]
            if new_user:
                name = st.text_input("Nome do usuário", max_chars=100)
                browser = st.selectbox("Navegador preferido", BROWSERS)
            primary = st.text_input(
                "Senha",
                type="password",
                label_visibility="collapsed",
                placeholder="",
                help="A senha própria fica apenas na memória enquanto o app está aberto.",
            )
            st.caption("Se escolher uma senha, guarde-a para recuperar seu perfil.")
            submitted = st.form_submit_button(
                "Entrar",
                type="primary",
                icon=":material/lock_open:",
                width="stretch",
            )

        if any(existing.values()):
            with st.expander("Esqueci a senha", icon=":material/key_off:"):
                st.warning(
                    "Não existe senha mestra. A redefinição apaga somente Perfil, currículos e "
                    "configurações cifradas; as vagas públicas e o histórico são mantidos."
                )
                confirmed = st.checkbox(
                    "Entendo que os dados privados cifrados não poderão ser recuperados",
                    key="confirm_private_vault_reset",
                )
                if st.button(
                    "Redefinir perfil privado",
                    icon=":material/restart_alt:",
                    disabled=not confirmed,
                    width="stretch",
                ):
                    try:
                        reset_private_vaults()
                        st.session_state["private_vaults_reset"] = True
                        st.rerun()
                    except (OSError, ValueError) as exc:
                        st.error(f"Não foi possível redefinir: {exc}")

        if st.button(
            "Fechar Q.U.A.T.I.",
            icon=":material/power_settings_new:",
            width="stretch",
            key="shutdown_from_gate",
        ):
            try:
                request_app_shutdown()
                st.info("Encerrando o Q.U.A.T.I.…")
                st.stop()
            except (OSError, ValueError) as exc:
                st.error(f"Não foi possível encerrar: {exc}")

    if submitted:
        try:
            if new_user:
                if primary:
                    validate_local_passphrase(primary)
                user = create_user(base_database_path().parent, name, browser)
            else:
                user = launch_user or users[selected]
            st.session_state["local_user_id"] = user.id
            st.session_state["local_user_name"] = user.name
            st.session_state["local_user_browser"] = user.browser
            start_local_session(primary)
            st.rerun()
        except (OSError, ValueError) as exc:
            st.error(str(exc))
            if not primary and any(existing.values()):
                st.info("Se estes dados já existiam, informe a senha usada para protegê-los.")
    return False


def flash(message: str) -> None:
    st.session_state["flash_message"] = message


def render_flash() -> None:
    message = st.session_state.pop("flash_message", None)
    if message:
        st.success(message)
