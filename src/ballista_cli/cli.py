import os
import subprocess
from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer
import yaml
from async_typer import AsyncTyper
from ballista_sdk.adapters.exceptions import ArtifactNotFound
from ballista_sdk.adapters.infrastructure import (
    create_context_from_provided_services,
    create_context_from_service_requirements,
    pair_artifact_settings_with_values,
    pair_resource_settings_with_values,
    resolve_artifact_requirements,
    service_requirements_from_provided_resource,
    transport_resource_provider,
)
from ballista_sdk.adapters.primitives import (
    ArtifactReference,
    BoundArtifactSetting,
    BoundResourceSetting,
    BoundSetting,
    ProvidedResourceReference,
)
from ballista_sdk.bolts.v1 import BoltV1Factory

from .compose import compose_cli
from .environments import get_available_environments, get_local_bolt, get_local_environment
from .list import list_cli

cli = AsyncTyper()
cli.add_typer(compose_cli, hidden=True, name="compose", short_help="docker compose entry point")
cli.add_typer(list_cli, name="list", short_help="List stuff")


@cli.command(short_help="initialize a new ballista powered project")
def init(project: Annotated[str, typer.Argument(help="Name of new project.")]):
    # TODO: Need to pick an api, so just use v1 for now. We'll probably want a default version with compatibility for old ones up to a certain date.
    if True:
        bolt_factory = BoltV1Factory()

    project_path = Path(project)

    if project_path.exists():
        raise ValueError(f'Path "{project_path}" already exists.')

    bolt_path = project_path / "ballista.yaml"

    os.makedirs(project_path)
    new_bolt = bolt_factory.create_bolt(project=project, version="0.1.0")
    with open(bolt_path, "w") as f:
        yaml.dump(new_bolt.model_dump(), f)


@cli.command(
    short_help="Build artifacts defined in ballista.yaml",
    help="""Build a path containing a ballista.yaml into a Launch-able Bolt.

Defined artifacts contained in a ballista.yaml will be built and ready to be Launched.
""",
)
def build(
    artifact_names: Annotated[list[str] | None, typer.Argument(help="List of artifacts to buid.")] = None,
    artifact_types: Annotated[
        list[str] | None,
        typer.Option(help="List of specified Artifact Types to build."),
    ] = None,
):
    ballista_bolt = get_local_bolt(artifact_names=artifact_names)

    for artifact in ballista_bolt.artifacts:
        docker_image = artifact.type.docker_image
        if not docker_image or not docker_image.build:
            continue

        image_name = f"{ballista_bolt.project}_{artifact.name}:{ballista_bolt.version}"
        path = os.getcwd()
        dockerfile = docker_image.build.dockerfile or "Dockerfile"

        commands = ["docker", "build", "-t", image_name, "-f", dockerfile]
        if build_target := docker_image.build.target:
            commands.extend(["--target", build_target])
        commands.append(path)

        # TODO: This needs to do more to properly build an artifact depending on type
        subprocess.run(commands)


@cli.command(short_help="Start local development environment.")
async def up(artifact_names: Annotated[list[str] | None, typer.Option("-a", "--artifact")] = None):
    bolt = get_local_bolt(artifact_names=artifact_names)
    environment, adapter = await get_local_environment(required=True)

    await adapter.interact(bolt=bolt, environment=environment)


@cli.command(short_help="Provision resources needed for local development environment.")
async def provision(artifact_names: Annotated[list[str] | None, typer.Option("-a", "--artifact")] = None):
    bolt = get_local_bolt(artifact_names=artifact_names)
    environment, adapter = await get_local_environment(required=True)

    resource_providers, _ = await resolve_artifact_requirements(adapter, environment, bolt, externalized=True)

    transports = {
        ref: await transport_resource_provider(adapter, environment, rpr, externalized=True)
        for ref, rpr in resource_providers.items()
        if rpr.provided_resource.transport
    }
    settings = []
    for artifact in bolt.artifacts:
        if artifact.execution is None:
            continue

        settings.extend(await pair_artifact_settings_with_values(bolt, artifact))

        artifact_ref = ArtifactReference(project_name=bolt.project, artifact_name=artifact.name, version=bolt.version)
        for resource_requirement in artifact.execution.requires.resources:
            provided_resource_ref = ProvidedResourceReference(
                resource_requirement.project_name, resource_requirement.resource_name
            )

            if provided_resource_ref not in resource_providers:
                raise ValueError("BLOOP")
            if provided_resource_ref not in transports:
                raise ValueError("BLAP")

            rpr = resource_providers[provided_resource_ref]
            transport = transports[provided_resource_ref]

            resource_settings = await pair_resource_settings_with_values(
                transport, environment, artifact_ref, rpr, resource_requirement
            )
            settings.extend(resource_settings)

    with adapter.configs_adapter as configs, adapter.secrets_adapter as secrets:
        for setting, value in settings:
            if setting.setting.sensitive:
                secrets.write(environment, setting, value)
            else:
                configs.write(environment, setting, value)


@cli.command(short_help="Teardown local development environment.")
async def down(artifact_names: Annotated[list[str] | None, typer.Option("-a", "--artifact")] = None):
    bolt = get_local_bolt(artifact_names=artifact_names)
    environment, adapter = await get_local_environment(required=True)

    await adapter.remove(environment, bolt)


@cli.command(short_help="Deploy to an environment.")
async def deploy(environment_name: str, allow_unknown_environment: bool = False):
    environments = await get_available_environments(include_remotes=True, environment_names=[environment_name])

    if not environments:
        print(f'Unknown environment "{environment_name}".')

        typer.Exit(1)
        return
    else:
        environment, adapter = environments[0]

    bolt = get_local_bolt()

    await adapter.deploy(environment, bolt)


run_cli = AsyncTyper()
cli.add_typer(
    run_cli, name="run", short_help="Execute a local command with the runtime environment of the designated artifact."
)


@run_cli.callback(invoke_without_command=True)
async def run(artifact_name: str, commands: Annotated[list[str], typer.Argument()]):
    environment, adapter = await get_local_environment(required=True)
    bolt = get_local_bolt()

    artifact = None
    remaining_artifact_names = []
    for bolt_artifact in bolt.artifacts:
        if not bolt_artifact.execution:
            continue

        if bolt_artifact.name == artifact_name:
            artifact = bolt_artifact

        else:
            remaining_artifact_names.append(bolt_artifact.name)

    if not artifact or not artifact.execution:
        raise ArtifactNotFound(ArtifactReference(bolt.project, artifact_name, bolt.version))

    remaining_bolt = None
    if remaining_artifact_names:
        remaining_bolt = bolt.model_copy(
            update={"artifacts": [artifact for artifact in bolt.artifacts if artifact.name in remaining_artifact_names]}
        )

    if remaining_bolt:
        await adapter.deploy(environment, remaining_bolt, wait=True)

    artifact_ref = ArtifactReference(artifact_name=artifact.name, project_name=bolt.project, version=bolt.version)
    bound_configs: list[tuple[str, BoundSetting]] = []
    bound_secrets: list[tuple[str, BoundSetting]] = []
    bound_configs.extend(
        [
            (c.name, BoundArtifactSetting(artifact_ref=artifact_ref, setting=c))
            for c in artifact.execution.requires.configs
        ]
    )
    bound_secrets.extend(
        [
            (s.name, BoundArtifactSetting(artifact_ref=artifact_ref, setting=s))
            for s in artifact.execution.requires.secrets
        ]
    )
    resource_providers, service_providers = await resolve_artifact_requirements(
        adapter, environment, bolt, externalized=True
    )

    resource_service_requirements = artifact.execution.requires.services.copy()
    for resource_requirement in artifact.execution.requires.resources:
        provided_resource_ref = ProvidedResourceReference(
            project_name=resource_requirement.project_name, resource_name=resource_requirement.resource_name
        )
        resource_instance = resource_requirement.resource_instance
        _, provided_resource = resource_providers[provided_resource_ref]

        bound_configs.extend(
            [
                (
                    c.name,
                    BoundResourceSetting(artifact_ref, provided_resource_ref, c, resource_instance),
                )
                for c in provided_resource.configs
            ]
        )
        bound_secrets.extend(
            [
                (
                    s.name,
                    BoundResourceSetting(artifact_ref, provided_resource_ref, s, resource_instance),
                )
                for s in provided_resource.secrets
            ]
        )

        if provided_resource.linked.services:
            resource_service_requirements.extend(
                service_requirements_from_provided_resource(provided_resource, resource_requirement)
            )

    execution_parameters = await adapter.get_execution_parameters(environment, bolt)
    artifact_execution_parameters = execution_parameters.artifact_params(environment, bolt, artifact)

    context = os.environ.copy()
    context.update(
        create_context_from_service_requirements(
            artifact.execution.requires.services + resource_service_requirements, service_providers
        )
    )
    context.update(
        create_context_from_provided_services(
            artifact.execution.provides.services, artifact_execution_parameters.external_services
        )
    )

    for settings_adapter, bound_settings in (
        (adapter.configs_adapter, bound_configs),
        (adapter.secrets_adapter, bound_secrets),
    ):
        with settings_adapter as settings:
            for key, bound_setting in bound_settings:
                if settings.exists(environment, bound_setting):
                    v = settings.read(environment, bound_setting)
                    context[key.upper().replace("-", "_")] = str(v)

                elif bound_setting.setting.required:
                    raise ValueError("MISSING SETTING VALUE")

    subprocess.run(commands, env=context)

    if remaining_bolt:
        await adapter.remove(environment, remaining_bolt)
