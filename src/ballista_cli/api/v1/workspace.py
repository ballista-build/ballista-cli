from typing import Annotated, Literal

from ballista_sdk.api.v1 import DefaultExecutionParameters
from pydantic import BaseModel, Field


class LocalEnvironmentConfiguration(BaseModel):
    adapter: Annotated[
        Literal["docker_compose", "kubernetes_api"],
        Field(description="Infrastructure Adapter to use for Environment."),
    ]

    default_execution_parameters: Annotated[
        DefaultExecutionParameters, Field(default_factory=DefaultExecutionParameters)
    ]


class Workspace(BaseModel):
    """Workspace configuration."""

    api_version: Literal["v1"] = "v1"
    # kind: Literal["ballista.build/v1/Workspace"]

    local_environment: Annotated[
        LocalEnvironmentConfiguration | None, Field(description="Configuration for local development environment.")
    ] = None

    kubeconfig_environments: Annotated[
        bool,
        Field(description="Automatically connect existing .kubeconfig entries with as KubernetesAPI Environments."),
    ] = True
