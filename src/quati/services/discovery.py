from __future__ import annotations

import re
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

from quati.ai.matching import detect_seniority
from quati.config.sources import load_source_catalog, portal_endpoint
from quati.core.browser.interface import Browser
from quati.domain import JobInput, JobRecord, is_pcd_eligible_text
from quati.domain.job import clean_text, normalized_key, publication_datetime
from quati.location import (
    brazilian_state_name,
    canonical_brazilian_location,
    distance_km,
    has_explicit_brazilian_state,
    location_country,
    location_state_abbreviation,
    resolve_brazilian_city,
    split_brazilian_location,
)
from quati.plugins.base import JobPlugin
from quati.profile import WORK_MODES
from quati.storage import SQLiteJobRepository

from .collector import CollectionResult, JobCollector

SUPPORTED_DISCOVERY_SOURCES = (
    "quem_contrata_ciber",
    "adzuna",
    "jsearch",
    "indeed",
    "linkedin",
    "glassdoor",
    "empregos",
    "empregando_brasil",
    "solides",
    "gupy",
    "vagas_com",
    "jobicy",
    "remoteok",
    "remotive",
    "remotar",
    "himalayas",
    "mindsight",
    "latojobs",
    "inhire",
    "greenhouse",
    "lever",
    "ashby",
    "smartrecruiters",
    "recruitee",
    "workable",
)
SUPPORTED_PARTIAL_SOURCES: tuple[str, ...] = ()
SUPPORTED_ASSISTED_SOURCES = (
    "linkedin_easy_apply",
    "weworkremotely",
    "jobbol",
    "programathor",
    "bne",
)
SUPPORTED_SEARCH_SOURCES = (
    SUPPORTED_DISCOVERY_SOURCES + SUPPORTED_PARTIAL_SOURCES + SUPPORTED_ASSISTED_SOURCES
)
_RECENCY_SECONDS = {"24h": "86400", "7d": "604800", "30d": "2592000"}
_RECENCY_DAYS = {"24h": "1", "7d": "7", "30d": "30"}
_LEVEL_CODES = {"Estágio": "1", "Júnior": "2", "Pleno": "3", "Sênior": "4"}
_LINKEDIN_WORK_MODE_CODES = {"Presencial": "1", "Remoto": "2", "Híbrido": "3"}
_REMOTE_RE = re.compile(r"\b(remoto|remote|home office|teletrabalho)\b")
_HYBRID_RE = re.compile(r"\b(hibrido|hybrid)\b")
_ONSITE_RE = re.compile(r"\b(presencial|on site|onsite)\b")
_REMOTE_FILTERED_SOURCES = frozenset({"gupy", "indeed", "programathor"})


@dataclass(frozen=True, slots=True)
class SearchRequest:
    keywords: str
    location: str = ""
    sources: tuple[str, ...] = SUPPORTED_DISCOVERY_SOURCES
    recency: str = "7d"
    remote_only: bool = False
    roles: tuple[str, ...] = ()
    levels: tuple[str, ...] = ()
    work_modes: tuple[str, ...] = ()
    max_distance_km: int = 80
    pcd_only: bool = False
    include_unknown_metadata: bool = True
    include_unknown_date: bool = False
    broad: bool = False

    def __post_init__(self) -> None:
        keywords = clean_text(self.keywords, max_length=300)
        location = clean_text(self.location, max_length=200)
        if normalized_key(location) in {"brasil", "brazil"}:
            location = ""
        elif location:
            city, state = split_brazilian_location(location)
            if not state or (city and not has_explicit_brazilian_state(location)):
                raise ValueError("Selecione o estado e, se quiser, uma cidade válida.")
            location = canonical_brazilian_location(city, state)
        sources = tuple(
            dict.fromkeys(clean_text(item, max_length=20).lower() for item in self.sources)
        )
        roles = tuple(
            dict.fromkeys(role for item in self.roles if (role := clean_text(item, max_length=100)))
        )
        levels = tuple(dict.fromkeys(clean_text(item, max_length=20) for item in self.levels))
        work_modes = tuple(
            dict.fromkeys(clean_text(item, max_length=20) for item in self.work_modes)
        )
        if not keywords and not roles:
            raise ValueError("Informe ao menos um cargo ou palavra-chave.")
        if len(roles) > 5:
            raise ValueError("Use no máximo cinco cargos por busca.")
        if any(level not in _LEVEL_CODES for level in levels):
            raise ValueError("Nível profissional inválido.")
        if any(mode not in WORK_MODES for mode in work_modes):
            raise ValueError("Modalidade de trabalho inválida.")
        if not 1 <= self.max_distance_km <= 500:
            raise ValueError("O raio da busca deve estar entre 1 e 500 km.")
        if not sources or any(source not in SUPPORTED_SEARCH_SOURCES for source in sources):
            raise ValueError("Selecione ao menos uma fonte compatível.")
        if self.recency not in {"any", *_RECENCY_SECONDS}:
            raise ValueError("Período inválido.")
        object.__setattr__(self, "keywords", keywords)
        object.__setattr__(self, "location", location)
        object.__setattr__(self, "sources", sources)
        object.__setattr__(self, "roles", roles)
        object.__setattr__(self, "levels", levels)
        object.__setattr__(self, "work_modes", work_modes)
        if self.broad:
            object.__setattr__(self, "location", "")
            object.__setattr__(self, "recency", "any")
            object.__setattr__(self, "remote_only", False)
            object.__setattr__(self, "levels", ())
            object.__setattr__(self, "work_modes", ())
            object.__setattr__(self, "pcd_only", False)


    def queries_for(self, source: str) -> tuple[str, ...]:
        if self.broad:
            originals = self.roles or (self.keywords,)
            if source in SUPPORTED_ASSISTED_SOURCES:
                return originals
            queries = []
            for role in originals:
                if source == "himalayas":
                    queries.extend((_remote_query(role), role))
                else:
                    queries.extend(role_query_variants(role))
            return tuple(dict.fromkeys(queries))
        if source == "jobbol" and self.roles:
            return self.roles
        if self.roles:
            return tuple(f"{role} {self.keywords}".strip()[:300] for role in self.roles)
        return (self.keywords,)


@dataclass(frozen=True, slots=True)
class SearchTarget:
    source: str
    url: str
    label: str = ""
    apply_text_filter: bool = False


@dataclass(frozen=True, slots=True)
class SourceDiscoveryResult:
    source: str
    url: str
    collection: CollectionResult | None = None
    error: str = ""


@dataclass(frozen=True, slots=True)
class DiscoveryResult:
    sources: tuple[SourceDiscoveryResult, ...]
    assisted: tuple[SearchTarget, ...] = ()

    @property
    def found(self) -> int:
        return sum(item.collection.found for item in self.sources if item.collection)

    @property
    def inserted(self) -> int:
        return sum(item.collection.inserted for item in self.sources if item.collection)

    @property
    def updated(self) -> int:
        return sum(item.collection.updated for item in self.sources if item.collection)

    @property
    def filtered(self) -> int:
        return sum(item.collection.filtered for item in self.sources if item.collection)


def build_search_targets(request: SearchRequest) -> tuple[SearchTarget, ...]:
    builders = {
        "adzuna": _adzuna_url,
        "indeed": _indeed_url,
        "linkedin": _linkedin_public_url,
        "glassdoor": _glassdoor_public_url,
        "empregos": _empregos_url,
        "empregando_brasil": _empregando_brasil_url,
        "solides": _solides_url,
        "gupy": _gupy_url,
        "vagas_com": _vagas_com_url,
        "mindsight": _mindsight_url,
        "latojobs": _latojobs_url,
    }
    targets = tuple(
        SearchTarget(source, builders[source](request, query))
        for source in request.sources
        if source in builders
        for query in request.queries_for(source)
    )
    if "quem_contrata_ciber" in request.sources:
        targets += (SearchTarget(
            "quem_contrata_ciber", portal_endpoint("quem_contrata_ciber", "search_url"),
            label="Catálogo de empresas", apply_text_filter=True,
        ),)
    if "jsearch" in request.sources:
        terms = request.roles or (request.keywords,)
        targets += tuple(
            SearchTarget("jsearch", portal_endpoint("jsearch", "search_url") + "?" +
                         urlencode({"query": term + " Brasil"}))
            for term in terms
        )
    if "jobicy" in request.sources:
        url = portal_endpoint("jobicy", "search_url") + "?count=50&geo=brazil&order=newest"
        targets += (SearchTarget("jobicy", url, apply_text_filter=True),)
    if "remoteok" in request.sources:
        targets += (SearchTarget(
            "remoteok", portal_endpoint("remoteok", "search_url"), apply_text_filter=True
        ),)
    if "remotar" in request.sources:
        targets += (SearchTarget("remotar", portal_endpoint("remotar", "search_url")),)
    if "remotive" in request.sources:
        targets += (SearchTarget("remotive", portal_endpoint("remotive", "search_url")),)
    if "himalayas" in request.sources:
        targets += tuple(
            SearchTarget("himalayas", portal_endpoint("himalayas", "search_url") + "?" +
                         urlencode({"q": query if request.broad else _remote_query(query),
                                    "country": "BR", "sort": "recent", "page": 1}))
            for query in request.queries_for("himalayas")
        )
    return tuple(dict.fromkeys(targets))


def build_assisted_search_targets(request: SearchRequest) -> tuple[SearchTarget, ...]:
    builders = {
        "linkedin_easy_apply": _linkedin_assisted_url,
        "weworkremotely": _weworkremotely_url,
        "jobbol": _jobbol_url,
        "programathor": _programathor_url,
        "bne": _bne_url,
    }
    generated = tuple(
        SearchTarget(source, builders[source](request, query), label=query)
        for source in request.sources
        if source in builders
        for query in request.queries_for(source)
    )
    company_pages = tuple(
        SearchTarget(company.source, company.url, label=company.name)
        for company in load_source_catalog().companies
        if company.enabled
        and company.source in request.sources
        and company.source not in SUPPORTED_DISCOVERY_SOURCES
    )
    return generated + company_pages


def build_company_targets(request: SearchRequest) -> tuple[SearchTarget, ...]:
    """Complementa a descoberta com páginas públicas declaradas no catálogo local."""
    return tuple(
        SearchTarget(
            company.source,
            company.url,
            label=company.name,
            apply_text_filter=True,
        )
        for company in load_source_catalog().companies
        if company.enabled
        and company.source in request.sources
        and company.source in SUPPORTED_DISCOVERY_SOURCES
    )


class MultiSourceDiscovery:
    def __init__(self, repository: SQLiteJobRepository, browser: Browser) -> None:
        self.repository = repository
        self.browser = browser

    def collect(self, request: SearchRequest, plugins: dict[str, JobPlugin]) -> DiscoveryResult:
        # Adapted from JobSpy's per-site worker pattern. Unlike its default executor,
        # limit concurrency and serialize all requests for the same source.
        automatic_targets = build_search_targets(request)
        company_targets = build_company_targets(request)
        groups: dict[str, list[SearchTarget]] = defaultdict(list)
        for target in (*automatic_targets, *company_targets):
            groups[target.source].append(target)
        if not groups:
            return DiscoveryResult((), build_assisted_search_targets(request))

        def collect_source(
            targets: list[SearchTarget],
        ) -> tuple[list[SourceDiscoveryResult], dict[str, SearchTarget]]:
            results: list[SourceDiscoveryResult] = []
            fallbacks: dict[str, SearchTarget] = {}
            unavailable = False
            for target in targets:
                if target in automatic_targets and unavailable:
                    continue
                plugin = plugins.get(target.source)
                if plugin is None:
                    results.append(
                        SourceDiscoveryResult(
                            target.source, target.url, error="Fonte indisponível."
                        )
                    )
                    continue
                try:
                    collection = JobCollector(self.repository, self.browser).collect(
                        plugin,
                        target.url,
                        rejection_reason=lambda job: job_rejection_reason(job, request),
                    )
                    results.append(SourceDiscoveryResult(target.source, target.url, collection))
                except (RuntimeError, ValueError) as exc:
                    if target in automatic_targets and (
                        target.source in {"linkedin", "glassdoor"} or any(
                            code in str(exc) for code in ("HTTP 403", "HTTP 429", "HTTP 401")
                        )
                    ):
                        unavailable = True
                    if target.source != "adzuna":
                        fallbacks[target.source] = SearchTarget(
                            target.source, portal_endpoint(target.source, "access_url"),
                            label="abrir portal (coleta indisponível)",
                        )
                    results.append(
                        SourceDiscoveryResult(
                            target.source,
                            target.url,
                            error=(
                                str(exc) if re.fullmatch(
                                    r"A fonte pública recusou a (?:consulta|coleta) "
                                    r"\(HTTP \d{3}\)\.",
                                    str(exc),
                                ) or str(exc) in {
                                    "Busca Indeed não permitida pelo robots.txt.",
                                    "Indeed temporariamente indisponível após recusa de acesso.",
                                    "Fonte temporariamente indisponível após recusa de acesso.",
                                    "Listagem pública sem anúncios reconhecidos.",
                                    "Catálogo de empresas desatualizado.",
                                    "Catálogo de empresas temporariamente indisponível.",
                                } else "A fonte recusou ou não expôs resultados públicos."
                            ),
                        )
                    )
            return results, fallbacks

        results: list[SourceDiscoveryResult] = []
        fallbacks: dict[str, SearchTarget] = {}
        with ThreadPoolExecutor(max_workers=min(3, len(groups))) as executor:
            for batch, links in executor.map(collect_source, groups.values()):
                results.extend(batch)
                fallbacks.update(links)
        return DiscoveryResult(
            tuple(results), (*build_assisted_search_targets(request), *fallbacks.values())
        )


def _gupy_url(request: SearchRequest, query: str) -> str:
    parameters: list[tuple[str, str]] = [
        ("jobName", query),
        ("limit", "20"),
        ("offset", "0"),
    ]
    if request.location:
        state = _state_from_location(request.location)
        if state:
            parameters.append(("state", state))
        city, _ = split_brazilian_location(request.location)
        if city:
            parameters.append(("city", city))
    if request.remote_only:
        parameters.append(("workplaceType", "remote"))
    return f"{portal_endpoint('gupy', 'search_url')}?{urlencode(parameters)}"


def _mindsight_url(request: SearchRequest, query: str) -> str:
    del request
    parameters = [("search", query), ("page", "1"), ("page_size", "20")]
    return f"{portal_endpoint('mindsight', 'search_url')}?{urlencode(parameters)}"


def _latojobs_url(request: SearchRequest, query: str) -> str:
    parameters: list[tuple[str, str]] = [("country", "Brazil"), ("search", query)]
    if request.location:
        city, _ = split_brazilian_location(request.location)
        if city:
            parameters.append(("city", city))
    if request.remote_only:
        parameters.append(("workMode", "remote"))
    return f"{portal_endpoint('latojobs', 'search_url')}?{urlencode(parameters)}"


def _adzuna_url(request: SearchRequest, query: str) -> str:
    parameters: list[tuple[str, str]] = [
        ("results_per_page", "50"),
        ("what", query),
        ("sort_by", "date"),
    ]
    if request.location:
        parameters.append(("where", request.location))
    if request.recency != "any":
        parameters.append(("max_days_old", _RECENCY_DAYS[request.recency]))
    return f"{portal_endpoint('adzuna', 'search_url')}?{urlencode(parameters)}"


def _indeed_url(request: SearchRequest, query: str) -> str:
    parameters = [("q", query), ("sort", "date")]
    if request.location:
        parameters.append(("l", request.location))
    if request.recency != "any":
        parameters.append(("fromage", _RECENCY_DAYS[request.recency]))
    if request.remote_only:
        parameters.append(("remotejob", "1"))
    return f"{portal_endpoint('indeed', 'search_url')}?{urlencode(parameters)}"


def _jobbol_url(request: SearchRequest, query: str) -> str:
    role_slug = _slug(query)
    route = f"{portal_endpoint('jobbol', 'search_url')}{role_slug}"
    if request.location:
        route += f"/{_slug(request.location)}"
    return route


def _programathor_url(request: SearchRequest, query: str) -> str:
    parameters: list[tuple[str, str]] = []
    if request.remote_only:
        parameters.append(("remoto", "true"))
    if len(request.levels) == 1:
        parameters.append(("expertise", request.levels[0]))
    suffix = f"?{urlencode(parameters)}" if parameters else ""
    return f"{portal_endpoint('programathor', 'search_url')}-{_slug(query)}{suffix}"


def _vagas_com_url(request: SearchRequest, query: str) -> str:
    slug = _slug(query)
    return f"{portal_endpoint('vagas_com', 'search_url')}vagas-de-{slug}?{urlencode({'q': query})}"


def _empregos_url(request: SearchRequest, query: str) -> str:
    route = f"{portal_endpoint('empregos', 'search_url')}{_slug(query)}"
    if request.location and normalized_key(request.location) not in {"brasil", "brazil"}:
        route += f"-em-{_slug(request.location)}"
    return route


def _bne_url(request: SearchRequest, query: str) -> str:
    route = f"{portal_endpoint('bne', 'search_url')}vagas-de-emprego-para-{_slug(query)}"
    if request.location and normalized_key(request.location) not in {"brasil", "brazil"}:
        route += f"-em-{_slug(request.location)}"
    return route


def _solides_url(request: SearchRequest, query: str) -> str:
    del request
    parameters = [("title", query), ("take", "14"), ("page", "1"), ("locations", "")]
    return f"{portal_endpoint('solides', 'search_url')}?{urlencode(parameters)}"


def _empregando_brasil_url(request: SearchRequest, query: str) -> str:
    parameters: list[tuple[str, str]] = [("q", query)]
    if request.location and normalized_key(request.location) not in {"brasil", "brazil"}:
        parameters.append(("city", request.location))
    if request.recency != "any":
        parameters.append(("published", request.recency))
    if request.remote_only:
        parameters.append(("remote", "1"))
    if request.pcd_only:
        parameters.append(("diversity", "pcd"))
    return f"{portal_endpoint('empregando_brasil', 'search_url')}?{urlencode(parameters)}"


def _linkedin_url(request: SearchRequest, query: str) -> str:
    parameters: list[tuple[str, str]] = [
        ("keywords", query),
        ("location", request.location or "Brasil"),
        ("sortBy", "DD"),
    ]
    if request.recency != "any":
        parameters.append(("f_TPR", f"r{_RECENCY_SECONDS[request.recency]}"))
    if request.levels:
        parameters.append(("f_E", ",".join(_LEVEL_CODES[level] for level in request.levels)))
    selected_modes = ("Remoto",) if request.remote_only else request.work_modes
    if selected_modes:
        parameters.append(
            ("f_WT", ",".join(_LINKEDIN_WORK_MODE_CODES[mode] for mode in selected_modes))
        )
    return f"{portal_endpoint('linkedin_easy_apply', 'search_url')}?{urlencode(parameters)}"


def _linkedin_public_url(request: SearchRequest, query: str) -> str:
    del request
    return portal_endpoint("linkedin", "search_url").rstrip("/") + "/" + _slug(query) + "-vagas"


def _glassdoor_public_url(request: SearchRequest, query: str) -> str:
    del request
    slug = _slug(query)
    return (
        portal_endpoint("glassdoor", "search_url").rstrip("/")
        + f"/{slug}-vagas-SRCH_KO0,{len(slug)}.htm"
    )


def _linkedin_assisted_url(request: SearchRequest, query: str) -> str:
    return _linkedin_url(request, query) + "&f_AL=true"


def _weworkremotely_url(request: SearchRequest, query: str) -> str:
    del request, query
    return portal_endpoint("weworkremotely", "access_url")


def _slug(value: str) -> str:
    slug = normalized_key(value).replace(" ", "-")[:160].strip("-")
    if not slug:
        raise ValueError("A busca não gerou um endereço público válido.")
    return slug


def _state_from_location(location: str) -> str:
    return brazilian_state_name(location_state_abbreviation(location))


def job_matches_search(job: JobInput | JobRecord, request: SearchRequest) -> bool:
    """Aplica um escopo uniforme quando o portal ignora parte dos filtros."""
    if request.pcd_only and not job_is_pcd_eligible(job):
        return False
    if job.source in {"jobicy", "remoteok", "remotive", "himalayas"}:
        if job.location not in {"Remoto — Global", "Remoto — América Latina", "Remoto — Brasil"}:
            return False
        return (
            request.remote_only or "Remoto" in request.work_modes
            or (not request.location and not request.work_modes)
        )
    if location_country(job.location) == "foreign":
        return False

    work_mode = _work_mode(job)
    selected_modes = set(request.work_modes)
    if request.remote_only:
        selected_modes = {"Remoto"}
    elif selected_modes == set(WORK_MODES) and not request.location:
        selected_modes = set()

    if not request.location:
        if not selected_modes:
            return True
        if (
            selected_modes == {"Remoto"}
            and work_mode == "Não informado"
            and job.source in _REMOTE_FILTERED_SOURCES
        ):
            return True
        if work_mode == "Não informado":
            return request.include_unknown_metadata and not request.remote_only and (
                selected_modes != {"Remoto"}
            )
        return work_mode in selected_modes

    if normalized_key(request.location) in {"brasil", "brazil"}:
        return not selected_modes or work_mode in selected_modes

    remote_selected = "Remoto" in selected_modes
    local_modes = selected_modes - {"Remoto"}
    if work_mode == "Remoto":
        return remote_selected
    if (
        selected_modes == {"Remoto"}
        and work_mode == "Não informado"
        and request.remote_only
        and job.source in _REMOTE_FILTERED_SOURCES
    ):
        return True
    if selected_modes and not local_modes:
        return False
    if work_mode == "Não informado" and local_modes and not request.include_unknown_metadata:
        return False
    if work_mode != "Não informado" and local_modes and work_mode not in local_modes:
        return False
    return _within_search_radius(job.location, request.location, request.max_distance_km)


def job_rejection_reason(job: JobInput | JobRecord, request: SearchRequest) -> str:
    """Primeiro filtro que rejeitou o anúncio; string vazia significa aceito."""
    if job.source not in request.sources:
        return "Fonte"
    if not job_matches_search_terms(job, request):
        return "Cargo/palavras"
    if request.broad:
        # Collection is independent of every optional display preference.
        return ""
    if request.pcd_only and not job_is_pcd_eligible(job):
        return "PCD"
    if not job_matches_search(job, request):
        return "Local/modalidade"
    level = detect_seniority(job)
    if request.levels and level not in request.levels:
        if level != "Não informado":
            return "Nível incompatível"
        if not request.include_unknown_metadata:
            return "Nível não informado"
    if request.recency != "any":
        # Himalayas publishes last-update timestamps; mark them separately in the UI.
        published = publication_datetime(job.published_at or job.updated_at)
        if published is None:
            return "" if request.include_unknown_date else "Data não informada"
        now = datetime.now(UTC)
        if not now - timedelta(seconds=int(_RECENCY_SECONDS[request.recency])) <= published <= now:
            return "Fora do período"
    return ""


def job_matches_result(job: JobInput | JobRecord, request: SearchRequest) -> bool:
    return not job_rejection_reason(job, request)


def job_is_pcd_eligible(job: JobInput | JobRecord) -> bool:
    return is_pcd_eligible_text(job.title, job.description)


def job_matches_search_terms(job: JobInput | JobRecord, request: SearchRequest) -> bool:
    """Filtra páginas inteiras de empresas sem exigir coincidência literal perfeita."""
    if request.broad:
        return bool(job_role_match(job, request.roles or (request.keywords,)))
    title = normalized_key(job.title)
    text = normalized_key(f"{job.title} {job.description[:8_000]}")
    remote = job.source in {
        "jobicy", "remoteok", "remotive", "himalayas", "quem_contrata_ciber",
    }
    role_matches = not request.roles or any(
        _query_similarity(role, title) >= 0.6 or _query_similarity(role, text) >= 0.75
        for original in request.roles
        for role in ((original, _remote_query(original)) if remote else (original,))
    )
    keyword_matches = not request.keywords or any(
        _query_similarity(keyword, text) >= 0.6
        for keyword in (
            (request.keywords, _remote_query(request.keywords)) if remote else (request.keywords,)
        )
    )
    return role_matches and keyword_matches


# Explicit, conservative variants. No arbitrary substring match or role substitution.
_ROLE_TOKEN_ALIASES = {
    "assis": "assistente", "assist": "assistente", "asst": "assistant",
    "assistentes": "assistente", "administrativa": "administrativo",
    "administrativas": "administrativo", "administrativos": "administrativo",
    "adm": "administrativo", "admin": "administrativo",
    "aux": "auxiliar", "auxiliares": "auxiliar",
    "anal": "analista", "analistas": "analista",
    "tec": "tecnico", "tecnica": "tecnico", "tecnicos": "tecnico",
    "tecnicas": "tecnico", "desenv": "desenvolvedor",
    "desenvolvedora": "desenvolvedor", "desenvolvedores": "desenvolvedor",
    "coord": "coordenador", "coordenadora": "coordenador",
    "financeira": "financeiro", "financeiras": "financeiro",
    "financeiros": "financeiro", "informacoes": "informacao",
}
_ROLE_STOPWORDS = frozenset({"a", "o", "as", "os", "da", "das", "de", "do", "dos", "e", "em"})
_ROLE_QUERY_VARIANTS = {
    "assistente administrativo": ("assistente adm", "assistente administrativa", "assis adm"),
    "auxiliar administrativo": ("auxiliar adm", "auxiliar administrativa", "aux adm"),
    "analista de seguranca da informacao": ("analista seguranca informacao", "analista seguranca"),
    "tecnico de suporte": ("tecnico suporte", "tec suporte"),
}
_MAX_ROLE_QUERIES = 4


def _role_tokens(value: str) -> tuple[str, ...]:
    text = normalized_key(value)
    text = re.sub(r"\badmin (assistant|asst)\b", "administrative assistant", text)
    text = re.sub(r"\b(administrative) asst\b", r"\1 assistant", text)
    return tuple(
        _ROLE_TOKEN_ALIASES.get(token, token)
        for token in text.split() if token not in _ROLE_STOPWORDS
    )


def role_query_variants(role: str) -> tuple[str, ...]:
    canonical = " ".join(_role_tokens(role))
    # Prefer the full spelling even if the user enters an abbreviation.
    known = {
        " ".join(_role_tokens(key)): (key, *variants)
        for key, variants in _ROLE_QUERY_VARIANTS.items()
    }
    choices = known.get(canonical, ())
    # For other roles, expand recognized abbreviations without guessing new occupations.
    expanded = " ".join(
        _ROLE_TOKEN_ALIASES.get(token, token) for token in normalized_key(role).split()
    )
    result = {}
    for value in (role, *choices, expanded):
        result.setdefault(normalized_key(value), value)
    return tuple(result.values())[:_MAX_ROLE_QUERIES]


def _near_phrase(query: tuple[str, ...], text: tuple[str, ...]) -> bool:
    if not query:
        return False
    if len(query) == 1:
        return query[0] in text
    # Match all terms within a short window, allowing intervening words / reversed order.
    # Require each term (including repetitions) rather than loose token overlap.
    expected = Counter(query)
    width = len(query) + 2
    for index, token in enumerate(text):
        if token not in expected:
            continue
        window = Counter(text[index:index + width])
        if all(window[word] >= count for word, count in expected.items()):
            return True
    return False


def job_role_match(job: JobInput | JobRecord, roles: tuple[str, ...]) -> str:
    """Rank title matches above body matches, without metadata-based exclusion."""
    title = _role_tokens(job.title)
    body = _role_tokens(job.description)
    queries = []
    for role in roles:
        queries.append(_role_tokens(role))
        if job.source in {
            "jobicy", "remoteok", "remotive", "himalayas", "quem_contrata_ciber",
        }:
            queries.append(_role_tokens(_remote_query(role)))
    if any(_near_phrase(query, title) for query in queries):
        return "Título"
    if any(_near_phrase(query, body) for query in queries):
        return "Descrição"
    return ""


_REMOTE_ROLE_ALIASES = {
    "assistente administrativo": "administrative assistant",
    "auxiliar administrativo": "administrative assistant",
    "analista de seguranca da informacao": "information security analyst",
    "analista de seguranca": "security analyst",
    "analista de suporte": "support analyst",
    "atendimento ao cliente": "customer support",
    "analista financeiro": "financial analyst",
}


def _remote_query(value: str) -> str:
    key = normalized_key(value)
    canonical = _role_tokens(value)
    for phrase, translation in _REMOTE_ROLE_ALIASES.items():
        if canonical == _role_tokens(phrase):
            return translation
    for phrase, translation in sorted(_REMOTE_ROLE_ALIASES.items(), key=lambda item: -len(item[0])):
        if key == phrase or key.startswith(phrase + " "):
            return translation + key[len(phrase):]
    return value


def _query_similarity(query: str, text: str) -> float:
    ignored = {"a", "as", "da", "das", "de", "do", "dos", "e", "em", "para"}
    normalized_text = normalized_key(text)
    normalized_query = normalized_key(query)
    if normalized_query and normalized_query in normalized_text:
        return 1.0
    tokens = {
        token for token in normalized_key(query).split() if len(token) >= 2 and token not in ignored
    }
    if not tokens:
        return 0.0
    text_tokens = set(normalized_text.split())
    return len(tokens & text_tokens) / len(tokens)


def _work_mode(job: JobInput | JobRecord) -> str:
    text = normalized_key(f"{job.location} {job.title} {job.description[:2_000]}")
    if _HYBRID_RE.search(text):
        return "Híbrido"
    if _REMOTE_RE.search(text):
        return "Remoto"
    if _ONSITE_RE.search(text):
        return "Presencial"
    return "Não informado"


def _within_search_radius(job_location: str, search_location: str, radius_km: int) -> bool:
    origin = resolve_brazilian_city(search_location)
    destination = resolve_brazilian_city(job_location)
    if origin and destination:
        return distance_km(origin, destination) <= radius_km
    search_state = location_state_abbreviation(search_location)
    if search_state and not origin:
        return location_state_abbreviation(job_location) == search_state
    search_key = normalized_key(search_location)
    job_key = normalized_key(job_location)
    return bool(search_key and job_key and search_key in job_key)
