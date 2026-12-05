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
from .gupy_mcp import GupyMCPPlugin
from .himalayas import HimalayasPlugin
from .inhire import InHirePlugin
from .jobicy import JobicyPlugin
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
        InHirePlugin(),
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
    return {plugin.name: plugin for plugin in plugins}
