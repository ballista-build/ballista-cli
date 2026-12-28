from typing import Annotated, Literal

import typer
from async_typer import AsyncTyper
from ballista_sdk.adapters.docker_compose.models import DockerComposeExtensionMessage, DockerComposeExtensionMetadata
from ballista_sdk.adapters.infrastructure import transport_resource_provider
from ballista_sdk.adapters.primitives import ArtifactReference
from ballista_sdk.api.v1 import ResourceRequirement

from .environments import get_local_environment


def _compose_extension_message(type: Literal["info", "debug", "error", "setenv", "rawsetenv"], message: str):
    print(DockerComposeExtensionMessage(type=type, message=message).model_dump_json(exclude_unset=True))


compose_cli = AsyncTyper(no_args_is_help=True)
# cli.add_typer(compose_cli, hidden=True, name="compose", short_help="docker compose entry point")


@compose_cli.callback()
def provider_callback(project_name: Annotated[str | None, typer.Option("--project-name")] = None):
    pass


@compose_cli.command("metadata")
def resource_provider_metadata():
    parameters = [
        {"name": "artifact-project", "description": "Artifact project name", "required": True, "type": "string"},
        {"name": "artifact-name", "description": "Artifact name", "required": True, "type": "string"},
        {"name": "artifact-version", "description": "Artifact version", "required": True, "type": "string"},
        {
            "name": "resource-requirement-json",
            "description": "ResourceRequirement data as JSON",
            "required": True,
            "type": "string",
        },
    ]

    metadata = DockerComposeExtensionMetadata.model_validate(
        {
            "description": "Ballista resource lifecycle management",
            "down": {"parameters": parameters},
            "stop": {"parameters": parameters},
            "up": {"parameters": parameters},
        }
    )
    print(metadata.model_dump_json(exclude_unset=True))


@compose_cli.command("up", short_help="up")
async def resource_provider_up(
    service_name: str,
    # From the options dict
    artifact_project_name: Annotated[str, typer.Option("--artifact-project")],
    artifact_name: Annotated[str, typer.Option("--artifact-name")],
    artifact_version: Annotated[str, typer.Option("--artifact-version")],
    resource_requirement_json: Annotated[str, typer.Option("--resource-requirement-json")],
):
    artifact_reference = ArtifactReference(
        project_name=artifact_project_name, artifact_name=artifact_name, version=artifact_version
    )
    resource_requirement = ResourceRequirement.model_validate_json(resource_requirement_json)

    environment, adapter = await get_local_environment(required=True)
    rpr = await adapter.resolve_resource_requirement(environment, resource_requirement)
    _compose_extension_message("debug", "Transporting Resource Provider")
    resource_provider = await transport_resource_provider(adapter, environment, rpr, externalized=True)


@compose_cli.command("stop", short_help="stop")
async def resource_provider_stop(
    service_name: str,
    # From the options dict
    artifact_project_name: Annotated[str, typer.Option("--artifact-project")],
    artifact_name: Annotated[str, typer.Option("--artifact-name")],
    artifact_version: Annotated[str, typer.Option("--artifact-version")],
    resource_requirement_json: Annotated[str, typer.Option("--resource-requirement-json")],
):
    _compose_extension_message("info", "STOP")


@compose_cli.command("down", short_help="down")
async def resource_provider_down(
    service_name: str,
    # From the options dict
    project_name: Annotated[str, typer.Option("--artifact-project")],
    artifact_name: Annotated[str, typer.Option("--artifact-name")],
    version: Annotated[str, typer.Option("--artifact-version")],
    resource_requirement_json: Annotated[str, typer.Option("--resource-requirement-json")],
):
    _compose_extension_message("info", "Sure go ahead")
