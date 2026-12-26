from __future__ import annotations

from quati.config import JobSourceConfiguration

from .adzuna import AdzunaPlugin
from .ats import (
    AshbyAPIPlugin,
    GreenhouseAPIPlugin,
    LeverAPIPlugin,
    RecruiteeAPIPlugin,
    SmartRecruitersAPIPlugin,
    WorkablePublicPlugin,
)
from .base import JobPlugin
from .ciber_catalog import CiberCatalogPlugin
from .gupy_mcp import GupyMCPPlugin
from .himalayas import HimalayasPlugin
from .indeed_public import IndeedPublicPlugin
from .inhire import InHirePlugin
from .jobicy import JobicyPlugin
from .jsearch import JSearchPlugin
from .public_job_boards import GlassdoorPublicPlugin, LinkedInPublicPlugin
from .remotar import RemotarPlugin
from .remoteok import RemoteOKPlugin
from .remotive import RemotivePlugin
from .structured import (
    EmpregandoBrasilPlugin,
    EmpregosPlugin,
    LatoJobsPlugin,
    MindsightPlugin,
    SolidesPlugin,
    VagasComPlugin,
    WorkdayPlugin,
)


def build_plugins(
    source_configuration: JobSourceConfiguration | None = None,
) -> dict[str, JobPlugin]:
    configuration = source_configuration or JobSourceConfiguration()
    plugins: list[JobPlugin] = [
        AdzunaPlugin(configuration.adzuna_app_id, configuration.adzuna_app_key),
        CiberCatalogPlugin(),
        InHirePlugin(),
        IndeedPublicPlugin(),
        LinkedInPublicPlugin(),
        GlassdoorPublicPlugin(),
        JobicyPlugin(),
        RemoteOKPlugin(),
        RemotivePlugin(),
        RemotarPlugin(),
        HimalayasPlugin(),
        GreenhouseAPIPlugin(),
        LeverAPIPlugin(),
        WorkdayPlugin(),
        AshbyAPIPlugin(),
        SmartRecruitersAPIPlugin(),
        RecruiteeAPIPlugin(),
        WorkablePublicPlugin(),
        EmpregosPlugin(),
        EmpregandoBrasilPlugin(),
        SolidesPlugin(),
        MindsightPlugin(),
        LatoJobsPlugin(),
        GupyMCPPlugin(),
        VagasComPlugin(),
    ]
    if configuration.jsearch_enabled:
        plugins.append(JSearchPlugin(configuration.jsearch_api_key))
    return {plugin.name: plugin for plugin in plugins}
