import sqlite3
from collections import Counter, defaultdict
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import streamlit as st

from quati.ai import (
    detect_seniority,
    detect_work_mode,
    rank_jobs_for_profile,
)
from quati.config import load_source_catalog
from quati.core.browser import PlaywrightBrowser
from quati.domain.job import (
    normalized_key,
    publication_datetime,
    safe_table_text,
    utc_now,
)
from quati.domain.job_links import job_link_identity
from quati.location import (
    BRAZILIAN_STATES,
    brazilian_cities,
    canonical_brazilian_location,
)
from quati.plugins.jsearch import direct_application_url
from quati.portals import (
    AUTOMATIC_PORTAL_IDS,
    PORTALS_BY_ID,
    SEARCHABLE_PORTAL_IDS,
)
from quati.profile import JOB_LEVELS, WORK_MODES, preference_values
from quati.services import (
    JobCollector,
    MultiSourceDiscovery,
    SearchRequest,
    job_is_pcd_eligible,
)
from quati.services.discovery import job_matches_search, job_role_match
from quati.services.jobspy_html import parse_saved_html
from quati.services.jobspy_records import MAX_BYTES, parse_records, store_records
from quati.ui import (
    get_job_source_configuration,
    get_plugins,
    get_repository,
)
from quati.ui.context import flash, render_flash

repository = get_repository()
plugins = get_plugins()
profile = st.session_state.get("candidate_profile")
source_configuration = get_job_source_configuration()
repository.archive_stale_jobs(older_than_days=60)
render_flash()
st.header("Buscar vagas")
st.caption(
    "Busque vagas públicas nos portais escolhidos. Com um perfil preenchido, os resultados "
    "também recebem uma nota de compatibilidade."
)

if st.session_state.pop("open_prepared_application", False):
    st.switch_page("app_pages/applications.py")

page_layout = st.container(horizontal=True, gap="large")
filters_panel = page_layout.container(width=400)
results_panel = page_layout.container(width="stretch")

SOURCE_LABELS = {portal_id: portal.label for portal_id, portal in PORTALS_BY_ID.items()}
SOURCE_LABELS.update({"zip_recruiter": "ZipRecruiter", "google": "Google Jobs", "seek": "SEEK"})
STATE_LABELS = dict(BRAZILIAN_STATES)
RECENCY_LABELS = {
    "24h": "Últimas 24 horas",
    "7d": "Últimos 7 dias",
    "30d": "Últimos 30 dias",
    "any": "Qualquer data",
}
SEARCH_FORM_VERSION = 16
FREE_SEARCH = "Busca livre"
PROFILE_SEARCH = "Cargos do Perfil"
LOADING_GIF = Path(__file__).parents[1] / "src" / "quati" / "assets" / "quati-loading.gif"


def source_label(source: str) -> str:
    return SOURCE_LABELS.get(source, source.replace("_", " ").title())


def score_label(value: int | None, missing: str) -> str:
    return f"{value}%" if value is not None else missing


@contextmanager
def loading_status(label: str):
    """Centraliza o asset animado em uma camada temporária durante a coleta."""
    placeholder = st.empty()
    with placeholder.container(
        key="job_loading_overlay",
        horizontal_alignment="center",
        vertical_alignment="center",
    ):
        with st.container(
            key="job_loading_content",
            width=380,
            horizontal_alignment="center",
            gap="xsmall",
        ):
            if LOADING_GIF.is_file():
                st.image(str(LOADING_GIF))
            st.caption(label, text_alignment="center")
    try:
        yield
    finally:
        placeholder.empty()


def discarded_jobs_label(count: int) -> str:
    noun = "ocorrência" if count == 1 else "ocorrências"
    return f"{count} {noun} sem correspondência com o cargo pesquisado"


profile_roles = list(preference_values(profile.target_roles))[:5] if profile else []
profile_sources = list(SEARCHABLE_PORTAL_IDS)
configured_company_sources = {
    company.source for company in load_source_catalog().companies if company.enabled
}
available_automatic_sources = [
    source
    for source in profile_sources
    if source in AUTOMATIC_PORTAL_IDS
    and (source != "adzuna" or source_configuration.adzuna_enabled)
    and (source != "jsearch" or source_configuration.jsearch_enabled)
    and source
    in {
        "adzuna",
        "jsearch",
        "quem_contrata_ciber",
        "jobicy",
        "remoteok",
        "remotive",
        "remotar",
        "himalayas",
        "solides",
        "empregos",
        "empregando_brasil",
        "gupy",
        "linkedin",
        "glassdoor",
        "indeed",
        "vagas_com",
        "mindsight",
        "latojobs",
        *configured_company_sources,
    }
]
profile_automatic_sources = list(available_automatic_sources)
# The remaining manual portals are opt-in rather than cluttering every search.
profile_assisted_sources = [
    source for source in ("linkedin_easy_apply",) if source in profile_sources
]
st.session_state.setdefault("job_search_roles", profile_roles)
st.session_state.setdefault("job_search_automatic_sources", profile_automatic_sources)
st.session_state.setdefault("job_search_assisted_sources", profile_assisted_sources)
legacy_keywords = profile.skills[:300] if profile else ""
previous_form_version = st.session_state.get("job_search_form_version", 1)
if previous_form_version == 15:
    selected = st.session_state["job_search_automatic_sources"]
    if "quem_contrata_ciber" not in selected:
        st.session_state["job_search_automatic_sources"] = [*selected, "quem_contrata_ciber"]
    st.session_state["job_search_form_version"] = SEARCH_FORM_VERSION
elif previous_form_version < SEARCH_FORM_VERSION:
    if st.session_state.get("job_search_keywords", "") == legacy_keywords:
        st.session_state["job_search_keywords"] = ""
    st.session_state["job_search_form_version"] = SEARCH_FORM_VERSION
    if st.session_state.get("job_search_mode") == "Compatíveis com o Perfil":
        st.session_state["job_search_mode"] = PROFILE_SEARCH
    st.session_state.pop("job_search_sources", None)
    st.session_state.pop("job_search_location", None)
    st.session_state.pop("job_search_automatic_sources", None)
    st.session_state.pop("job_search_assisted_sources", None)
    st.session_state["job_search_automatic_sources"] = profile_automatic_sources
    st.session_state["job_search_assisted_sources"] = profile_assisted_sources
st.session_state.setdefault("job_search_keywords", "")
st.session_state.setdefault("job_search_mode", FREE_SEARCH)

with filters_panel.expander("Entenda os modos", icon=":material/info:"):
    st.write(
        "**Automática:** as vagas entram nos resultados.  \n"
        "**Assistida:** a pesquisa abre pronta no portal.  \n"
        "**Por URL:** uma página pública específica é importada quando a fonte permite."
    )

with filters_panel.container(border=True):
    st.caption(
        "Adzuna e catálogo de portais ficam no menu Configurações → Adzuna e fontes."
    )

with filters_panel.container(border=True):
    st.subheader("Buscar vagas públicas")
    search_mode = st.segmented_control(
        "Modo de busca",
        (FREE_SEARCH, PROFILE_SEARCH),
        key="job_search_mode",
        width="stretch",
    )
    profile_mode = search_mode == PROFILE_SEARCH
    if profile_mode:
        roles = list(preference_values(profile.target_roles)) if profile else []
        keywords = ""
        if not roles:
            st.warning("Cadastre cargos de interesse no Perfil.")
            st.page_link("app_pages/profile.py", label="Completar Perfil")
        else:
            st.write("**Cargos:** " + " · ".join(roles))
            st.caption("A compatibilidade será calculada, mas não excluirá vagas da coleta.")
    else:
        role_options = list(st.session_state["job_search_roles"])
        roles = st.multiselect(
            "Cargos ou áreas", role_options, accept_new_options=True, max_selections=5,
            key="job_search_roles", placeholder="",
            help="Busca pelo cargo, incluindo variações e menções na descrição.",
        )
        keywords = st.text_input(
            "Palavras adicionais (opcional)", key="job_search_keywords", disabled=bool(roles),
            help="Termo de busca alternativo ao cargo. Refine os resultados depois da coleta.",
        )
    st.caption(
        "A coleta não restringe nível, modalidade, localização, data, PCD ou compatibilidade. "
        "Aplique esses filtros nos resultados."
    )
    with st.expander("Portais de coleta", icon=":material/travel_explore:"):
        automatic_sources = st.multiselect(
            "Coleta automática",
            available_automatic_sources,
            format_func=SOURCE_LABELS.get,
            key="job_search_automatic_sources",
            placeholder="",
            help="As vagas públicas compatíveis entram nos resultados e ficam salvas localmente.",
        )
        assisted_sources = st.multiselect(
            "Busca assistida ou por link",
            [source for source in profile_sources if source not in AUTOMATIC_PORTAL_IDS],
            format_func=SOURCE_LABELS.get,
            key="job_search_assisted_sources",
            placeholder="",
            help="Os filtros são preparados e a pesquisa continua no portal original.",
        )
        st.caption(
            "Greenhouse, Lever, SmartRecruiters, Ashby, Recruitee, Workable e InHire "
            "consultam somente as empresas declaradas no catálogo público."
        )
    sources = (*automatic_sources, *assisted_sources)
    search = st.button(
        "Buscar vagas do perfil" if profile_mode else "Buscar vagas",
        type="primary",
        icon=":material/search:",
        disabled=not sources or not (roles or keywords.strip()),
        width="stretch",
    )

if search:
    try:
        request = SearchRequest(
            keywords if not roles else "",
            sources=tuple(sources),
            roles=tuple(roles),
            broad=True,
        )
        with loading_status("Preparando e consultando as buscas..."):
            result = MultiSourceDiscovery(repository, PlaywrightBrowser()).collect(request, plugins)
        grouped = defaultdict(lambda: {"found": 0, "failed": 0, "raw": 0})
        rejected: Counter[str] = Counter()
        errors_by_source: dict[str, set[str]] = defaultdict(set)
        for item in result.sources:
            if item.collection:
                grouped[item.source]["found"] += item.collection.found
                grouped[item.source]["raw"] += item.collection.found + item.collection.filtered
                rejected.update(dict(item.collection.rejection_counts))
            else:
                grouped[item.source]["failed"] += 1
                if item.error:
                    errors_by_source[item.source].add(item.error)
        details = []
        external_links = []
        for source in request.sources:
            if source not in AUTOMATIC_PORTAL_IDS:
                external_links.append(source_label(source))
                continue
            summary = grouped[source]
            detail = f"{source_label(source)}: {summary['found']}/{summary['raw']}"
            if summary["failed"]:
                detail += f" ({summary['failed']} falha(s))"
            details.append(detail)
        st.session_state["job_results_filter"] = ""
        for key in (
            "result_company", "result_location", "result_state", "result_city",
            "result_recency", "result_sources", "result_levels", "result_modes",
            "result_pcd", "result_active", "result_missing_date", "result_radius",
        ):
            st.session_state.pop(key, None)
        st.session_state["last_search_job_ids"] = tuple(dict.fromkeys(
            job_id for item in result.sources if item.collection
            for job_id in item.collection.job_ids
        ))
        st.session_state.pop("last_import_job_ids", None)
        st.session_state["active_job_search_request"] = request
        st.session_state["active_job_search_mode"] = "profile" if profile_mode else "free"
        st.session_state.pop("profile_compatibility_threshold", None)
        st.session_state["job_results_min_score"] = 0
        st.session_state["assisted_search_targets"] = result.assisted

        st.session_state["search_diagnostics"] = [
            {"Fonte": source_label(source), "Coletadas": summary["raw"],
             "Aprovadas": summary["found"], "Falhas": summary["failed"],
             "Erro": " · ".join(sorted(errors_by_source[source]))}
            for source, summary in grouped.items()
        ]
        st.session_state["search_rejections"] = dict(rejected)
        unique_count = len(st.session_state["last_search_job_ids"])
        message_parts = [
            f"{unique_count} anúncios únicos por cargo; "
            f"{result.found + result.filtered} ocorrências consultadas"
        ]
        if result.inserted > 0:
            message_parts.append(f"{result.inserted} novas encontradas")
        if result.filtered > 0:
            message_parts.append(discarded_jobs_label(result.filtered))
        duplicates = result.found - unique_count
        if duplicates > 0:
            message_parts.append(f"{duplicates} ocorrências repetidas consolidadas")

        if details:
            message_parts.append("Fontes: " + ", ".join(details))

        if external_links:
            message_parts.append(f"Links externos: {', '.join(external_links)}")

        if not message_parts:
            message_parts.append("Nenhuma vaga encontrada")

        flash(" · ".join(message_parts))
        st.rerun()
    except ValueError as exc:
        st.error(str(exc))
    except sqlite3.Error:
        st.error("Não foi possível atualizar o banco local. Tente novamente.")

assisted_targets = st.session_state.get("assisted_search_targets") or ()
if assisted_targets:
    with results_panel.container(border=True):
        st.subheader("Continuar nos portais")
        st.write(
            "Abra cada pesquisa por cargo no navegador. Nenhum dado "
            "da página retorna ao Q.U.A.T.I."
        )
        columns = st.columns(2)
        for index, target in enumerate(assisted_targets):
            label = target.label or "vagas"
            columns[index % 2].link_button(
                f"{source_label(target.source)} · {label}",
                target.url,
                icon=":material/open_in_new:",
                width="stretch",
            )
        st.caption(
            "Nessas fontes, o Q.U.A.T.I. não lê nem copia a página de resultados. A candidatura "
            "continua no portal original."
        )

with filters_panel.expander("Coletar uma URL específica", icon=":material/link:"):
    with st.form("collect_jobs", border=False):
        source = st.selectbox(
            "Fonte",
            list(plugins),
            format_func=lambda key: (
                f"{plugins[key].display_name}"
                f"{' — experimental' if plugins[key].experimental else ''}"
            ),
        )
        entry_url = st.text_input("URL pública da busca ou página de vagas")
        collect = st.form_submit_button("Coletar URL", icon=":material/link:")

    if collect:
        try:
            with loading_status("Coletando página pública..."):
                result = JobCollector(repository, PlaywrightBrowser()).collect(
                    plugins[source], entry_url
                )
            flash(
                f"{result.inserted} novas; {result.updated} atualizadas; {result.found} total."
            )
            st.session_state.pop("active_job_search_request", None)
            st.session_state.pop("last_import_job_ids", None)
            st.session_state.pop("active_job_search_mode", None)
            st.session_state.pop("profile_compatibility_threshold", None)
            st.rerun()
        except (RuntimeError, ValueError) as exc:
            st.error(str(exc))

with filters_panel.expander("Importar anúncios (formato JobSpy)"):
    st.caption(
        "Importe arquivos obtidos com autorização. O QUATI não executa código externo, "
        "não abre páginas nem consulta suas sessões durante a importação."
    )
    with st.form("jobspy_records_import", border=False):
        upload = st.file_uploader(
            "Arquivo de anúncios", type=["csv", "json", "jsonl", "html"], max_upload_size=8,
        )
        html_site = st.selectbox("Origem se HTML", ("linkedin", "indeed"), format_func=source_label)
        import_requested = st.form_submit_button("Importar anúncios")
    if import_requested:
        if upload is None:
            st.warning("Selecione um arquivo de anúncios.")
        elif upload.size > MAX_BYTES:
            st.error("Arquivo excede 8 MB.")
        else:
            try:
                kind = Path(upload.name).suffix.lower().lstrip(".")
                parsed = (
                    parse_saved_html(upload.getvalue(), html_site) if kind == "html"
                    else parse_records(upload.getvalue(), kind)
                )
                if not parsed.jobs:
                    st.warning("Nenhum anúncio válido encontrado no arquivo.")
                else:
                    ids = store_records(repository, parsed)
                    st.session_state.pop("active_job_search_request", None)
                    st.session_state.pop("last_search_job_ids", None)
                    st.session_state.pop("active_job_search_mode", None)
                    st.session_state.pop("assisted_search_targets", None)
                    st.session_state["last_import_job_ids"] = ids
                    for key in (
                        "job_results_filter", "job_results_min_score", "result_company",
                        "result_location", "result_state", "result_city", "result_recency",
                        "result_sources", "result_levels", "result_modes", "result_pcd",
                        "result_active", "result_missing_date", "result_radius",
                    ):
                        st.session_state.pop(key, None)
                    flash(
                        f"{len(ids)} anúncios importados; {parsed.rejected} inválidos; "
                        f"{parsed.duplicates} duplicados no arquivo."
                    )
                    st.rerun()
            except (ValueError, sqlite3.Error) as exc:
                st.error(str(exc))

stats = repository.stats()
results_panel.caption(
    f"{stats['active_jobs']} ativas · {stats['total_jobs']} no histórico · "
    f"{stats['unread_alerts']} alertas. O app arquiva vagas que não reaparecem por 60 dias."
)

all_jobs = repository.list_jobs(limit=500, deduplicate=False)
active_search_request = st.session_state.get("active_job_search_request")
if isinstance(active_search_request, SearchRequest):
    all_jobs = repository.list_jobs_by_ids(st.session_state.get("last_search_job_ids", ()))
elif "last_import_job_ids" in st.session_state:
    all_jobs = repository.list_jobs_by_ids(st.session_state["last_import_job_ids"])

ranked_by_id = {}
if profile is not None:
    ranked = rank_jobs_for_profile(all_jobs, profile)
    ranked_by_id = {item.job.id: item.compatibility for item in ranked}
    all_jobs = [item.job for item in ranked]

available_sources = sorted({job.source for job in all_jobs})
results_panel.subheader("Resultados")
if "last_import_job_ids" in st.session_state:
    results_panel.caption(f"Última importação: {len(all_jobs)} anúncios.")
    if results_panel.button("Mostrar todas as vagas armazenadas", key="clear_import"):
        st.session_state.pop("last_import_job_ids", None)
        st.rerun()
if isinstance(active_search_request, SearchRequest):
    searched = ", ".join(active_search_request.roles) or active_search_request.keywords
    results_panel.caption(
        f"Última busca: {searched} · {len(all_jobs)} anúncios coletados por cargo."
    )
    results_panel.caption(
        "Nível, modalidade e data ausentes são exibidos como não informados. "
        "O status do anúncio deve ser confirmado no portal original."
    )
    if not all_jobs:
        results_panel.warning(
            "Nenhuma vaga exibida. Consulte o diagnóstico para distinguir falhas de filtros."
        )
    with results_panel.expander("Diagnóstico da última busca"):
        st.caption(
            "A coleta verifica apenas o cargo. Os totais por consulta podem repetir anúncios; "
            "os filtros da tabela são aplicados depois."
        )
        st.dataframe(st.session_state.get("search_diagnostics", []), hide_index=True)
        reasons = st.session_state.get("search_rejections", {})
        if reasons:
            st.write("Descartes: " + " · ".join(
                f"{reason}: {count}" for reason, count in reasons.items()
            ))
    if results_panel.button(
        "Mostrar todas as vagas armazenadas",
        icon=":material/database:",
        key="clear_active_job_search",
    ):
        st.session_state.pop("active_job_search_request", None)
        st.session_state.pop("last_search_job_ids", None)
        st.session_state.pop("active_job_search_mode", None)
        st.session_state.pop("profile_compatibility_threshold", None)
        st.session_state["job_results_min_score"] = 0
        st.rerun()
def clear_result_filters() -> None:
    for key in (
        "job_results_filter", "job_results_min_score", "result_company", "result_location",
        "result_state", "result_city", "result_recency", "result_sources", "result_levels",
        "result_modes", "result_pcd", "result_active", "result_missing_date", "result_radius",
    ):
        st.session_state.pop(key, None)


results_panel.button("Limpar filtros", on_click=clear_result_filters)
filter_bar = results_panel.columns([3, 2])
text_query = filter_bar[0].text_input(
    "Filtrar resultados",
    key="job_results_filter",
)
if text_query:
    results_panel.caption(
        "Limpe o campo para ver todos os resultados da busca."
    )
sort_mode = filter_bar[1].segmented_control(
    "Ordenar por",
    ["Relevância", "Compatibilidade", "Mais recentes"],
    default="Relevância",
)
st.session_state.setdefault("job_results_min_score", 0)
with results_panel.expander("Filtros dos resultados", expanded=True):
    filter_columns = st.columns(3)
    company_query = filter_columns[0].text_input("Empresa", key="result_company")
    location_query = filter_columns[1].text_input("Cidade ou local", key="result_location")
    display_period = filter_columns[2].selectbox(
        "Período (publicação ou atualização)", ("any", "24h", "7d", "30d"),
        format_func=RECENCY_LABELS.get, key="result_recency",
    )
    location_columns = st.columns(3)
    selected_state = location_columns[0].selectbox(
        "Estado", ("", *STATE_LABELS), key="result_state",
        format_func=lambda value: STATE_LABELS.get(value, value),
        on_change=lambda: st.session_state.pop("result_city", None),
    )
    selected_city = location_columns[1].selectbox(
        "Cidade", ("", *brazilian_cities(selected_state)) if selected_state else ("",),
        disabled=not selected_state, key="result_city",
    )
    search_radius = location_columns[2].number_input(
        "Raio (km)", min_value=1, max_value=500, value=80, key="result_radius",
        disabled=not selected_city,
    )
    selected_sources = st.multiselect(
        "Fontes", available_sources, format_func=source_label, key="result_sources",
        placeholder="",
    )
    selected_levels = st.pills(
        "Níveis da vaga", (*JOB_LEVELS, "Não informado"), selection_mode="multi",
        key="result_levels",
    )
    selected_modes = st.pills(
        "Modalidades da vaga", (*WORK_MODES, "Não informado"), selection_mode="multi",
        key="result_modes",
    )
    only_pcd = st.checkbox("Somente vagas explicitamente indicadas para PCD", key="result_pcd")
    include_missing_date = st.checkbox(
        "Incluir sem data ao filtrar por período", value=False, key="result_missing_date",
        disabled=display_period == "any",
    )
    min_score = st.slider(
        "Compatibilidade mínima", 0, 100, disabled=profile is None, key="job_results_min_score",
    )
    only_active = st.checkbox("Somente vagas ativas", value=False, key="result_active")

normalized_text = normalized_key(text_query)
normalized_company = normalized_key(company_query)
normalized_location = normalized_key(location_query)
source_filter = set(selected_sources) & set(available_sources)
level_filter = set(selected_levels)
mode_filter = set(selected_modes)
jobs = []
period_hours = {"24h": 24, "7d": 168, "30d": 720}.get(display_period)
period_cutoff = utc_now() - timedelta(hours=period_hours) if period_hours else None
selected_location = canonical_brazilian_location(selected_city, selected_state)
location_request = (
    SearchRequest("local", location=selected_location, recency="any",
                  work_modes=tuple(mode for mode in selected_modes if mode in WORK_MODES)
                  or ("Presencial", "Híbrido"), max_distance_km=int(search_radius))
    if selected_location else None
)
for job in all_jobs:
    searchable = normalized_key(f"{job.title} {job.company} {job.location} {job.description}")
    if normalized_text and normalized_text not in searchable:
        continue
    if normalized_company and normalized_company not in normalized_key(job.company):
        continue
    if normalized_location and normalized_location not in normalized_key(job.location):
        continue
    if source_filter and job.source not in source_filter:
        continue
    if only_active and job.status != "active":
        continue
    if period_cutoff:
        source_date = publication_datetime(job.published_at or job.updated_at)
        if source_date is None and not include_missing_date:
            continue
        if source_date is not None and source_date < period_cutoff:
            continue
    if location_request and not job_matches_search(job, location_request):
        continue
    if level_filter and detect_seniority(job) not in level_filter:
        continue
    if mode_filter and detect_work_mode(job) not in mode_filter:
        continue
    if only_pcd and not job_is_pcd_eligible(job):
        continue
    if profile is not None and ranked_by_id[job.id].compatibility_score < min_score:
        continue
    jobs.append(job)

if sort_mode == "Mais recentes":
    jobs.sort(
        key=lambda item: publication_datetime(item.published_at or item.updated_at)
        or datetime.min.replace(tzinfo=UTC),
        reverse=True,
    )
elif sort_mode == "Compatibilidade" and profile is not None:
    jobs.sort(
        key=lambda item: (ranked_by_id[item.id].compatibility_score, item.last_seen_at),
        reverse=True,
    )

elif isinstance(active_search_request, SearchRequest):
    searched_roles = active_search_request.roles or (active_search_request.keywords,)
    jobs.sort(
        key=lambda item: (
            job_role_match(item, searched_roles) == "Título",
            publication_datetime(item.published_at or item.updated_at)
            or datetime.min.replace(tzinfo=UTC),
        ),
        reverse=True,
    )

if profile is None:
    results_panel.info(
        "Preencha o perfil para calcular a compatibilidade. A pesquisa continua disponível."
    )
else:
    with results_panel.expander("Como a compatibilidade é calculada"):
        st.write(
            "O cálculo usa somente o Perfil salvo: cargo 35%, nível 25%, competências 25% "
            "e localização/modalidade 15%. Os filtros da busca não alteram a nota. Uma vaga "
            "um nível acima fica limitada a 70%; dois ou mais níveis acima, a 45%."
        )
        st.caption(
            "Quando falta informação, o cálculo mostra incerteza em vez de presumir uma boa "
            "compatibilidade. A distância usa uma base geográfica offline."
        )
        if not profile.target_roles:
            st.warning("Cadastre cargos de interesse no Perfil para avaliar aderência de cargo.")
        if not profile.target_levels:
            st.warning("Cadastre os níveis aceitos no Perfil para avaliar a senioridade.")

# Identificadores distintos podem representar vagas distintas, mesmo com título igual.
unique_jobs = {}
aggregators = {"jsearch", "quem_contrata_ciber"}
for job in jobs:
    try:
        key = job_link_identity(job.url) or direct_application_url(job.url)
    except ValueError:
        key = job.url
    existing = unique_jobs.get(key)
    if existing is None or (existing.source in aggregators and job.source not in aggregators):
        unique_jobs[key] = job
jobs = list(unique_jobs.values())
results_panel.caption(f"{len(jobs)} vagas exibidas de {len(all_jobs)} anúncios antes dos filtros.")
rows = []
for job in jobs:
    compatibility = ranked_by_id.get(job.id)
    rows.append(
        {
            "Anúncio": job.url,
            "Currículo": "✎",
            "Vaga": safe_table_text(
                f"{job.title} · PCD" if job_is_pcd_eligible(job) else job.title
            ),
            "Compatibilidade": compatibility.compatibility_score if compatibility else None,
            "Empresa": safe_table_text(job.company),
            "Local": safe_table_text(job.location),
            "Fonte": source_label(job.source),
            "Correspondência": (
                job_role_match(
                    job, active_search_request.roles or (active_search_request.keywords,)
                )
                if isinstance(active_search_request, SearchRequest) else ""
            ),
            "Nível": detect_seniority(job),
            "Modalidade": detect_work_mode(job),
            "Publicação": (
                date.strftime("%d/%m/%Y")
                if (date := publication_datetime(job.published_at)) else (
                    "Atualizada " + update.strftime("%d/%m/%Y")
                    if (update := publication_datetime(job.updated_at)) else "Não informada"
                )
            ),
        }
    )


def prepare_job_from_table() -> None:
    click = st.session_state.get("prepare_job_click")
    if not click:
        return
    row = int(click["row"])
    if not 0 <= row < len(jobs):
        return
    resumes = st.session_state.get("resume_library") or []
    resume_id = "profile" if profile is not None or not resumes else resumes[0].id
    repository.save_application(
        jobs[row].id,
        resume_id=resume_id,
        strategy="tailored",
        status="prepared",
    )
    st.session_state["application_bundle"] = None
    st.session_state["open_prepared_application"] = True
    flash("Vaga enviada para Preparar candidatura.")


event = results_panel.dataframe(
    rows,
    hide_index=True,
    key="jobs_selection",
    on_select="rerun",
    selection_mode="multi-row",
    height=500,
    width="stretch",
    row_height=42,
    column_config={
        "Anúncio": st.column_config.LinkColumn(
            "ABRIR",
            display_text="↗",
            help="Abrir o anúncio original no portal",
            width=72,
            pinned=True,
            alignment="center",
        ),
        "Currículo": st.column_config.ButtonColumn(
            "CV",
            type="tertiary",
            help="Preparar e personalizar o currículo para esta vaga",
            width=82,
            pinned=True,
            alignment="center",
            on_click=prepare_job_from_table,
            key="prepare_job_click",
        ),
        "Compatibilidade": st.column_config.ProgressColumn(
            "Compatibilidade", min_value=0, max_value=100, format="%d%%", width="small"
        ),
        "Vaga": st.column_config.TextColumn("Vaga", pinned=True, width="large"),
        "Empresa": st.column_config.TextColumn("Empresa", width="medium"),
        "Local": st.column_config.TextColumn("Local", width="medium"),
        "Fonte": st.column_config.TextColumn("Fonte", width="small"),
        "Correspondência": st.column_config.TextColumn("Correspondência", width="small"),
        "Nível": st.column_config.TextColumn("Nível", width="small"),
        "Modalidade": st.column_config.TextColumn("Modalidade", width="small"),
        "Publicação": st.column_config.TextColumn("Data da fonte", width="medium"),
    },
)
selected_indices = event.selection.rows
selected_jobs = [jobs[index] for index in selected_indices if index < len(jobs)]
results_panel.caption(f"{len(jobs)} vaga(s); {len(selected_jobs)} selecionada(s).")

if selected_jobs:
    if profile is not None:
        with results_panel.expander("Detalhes da compatibilidade"):
            for job in selected_jobs:
                compatibility = ranked_by_id[job.id]
                distance = (
                    f"{compatibility.distance_km:.0f} km"
                    if compatibility.distance_km is not None
                    else "não identificada"
                )
                st.text(f"{job.title} — {compatibility.compatibility_score}%")
                st.write(
                    f"Cargo: {score_label(compatibility.role_score, 'não configurado')} · "
                    f"Local: {score_label(compatibility.location_score, 'não configurado')} · "
                    f"Nível: {score_label(compatibility.seniority_score, 'não configurado')} · "
                    f"Competências: {score_label(compatibility.skills_score, 'não avaliado')}"
                )
                st.caption(
                    f"{compatibility.seniority}; {compatibility.work_mode}; distância {distance}. "
                    + "; ".join(compatibility.reasons)
                )
    profile_available = profile is not None
    resumes = st.session_state.get("resume_library") or []
    resume_options = (["profile"] if profile_available else []) + [item.id for item in resumes]
    resume_labels = {"profile": "Gerar usando o Perfil"}
    resume_labels.update({item.id: item.label for item in resumes})
    with results_panel.form("prepare_applications", border=True):
        st.subheader("Preparar candidatura para as vagas selecionadas")
        if resume_options:
            resume_id = st.selectbox(
                "Currículo base", resume_options, format_func=lambda key: resume_labels[key]
            )
            strategy_label = st.segmented_control(
                "Currículo para cada vaga", ["Padrão", "Direcionada"], default="Direcionada"
            )
            prepare = st.form_submit_button(
                "Preparar para aplicar", type="primary", icon=":material/send:"
            )
        else:
            st.info("Preencha o Perfil ou importe um currículo antes de continuar.")
            resume_id = ""
            strategy_label = "Padrão"
            prepare = False
    if prepare:
        strategy = "tailored" if strategy_label == "Direcionada" else "standard"
        for job in selected_jobs:
            repository.save_application(
                job.id, resume_id=resume_id, strategy=strategy, status="prepared"
            )
        flash(f"{len(selected_jobs)} vaga(s) pronta(s) para revisão.")
        st.switch_page("app_pages/applications.py")
