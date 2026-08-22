import os
import subprocess
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Literal, overload

import prettytable
import typer
import yaml
from async_typer import AsyncTyper
from ballista_sdk.adapters import EnvironmentWithAdapter
from ballista_sdk.adapters.docker_compose import DockerComposeInfrastructureAdapter
from ballista_sdk.adapters.kubernetes import KubernetesAPIInfrastructureAdapter
from ballista_sdk.api.v1 import Bolt, Environment, EnvironmentTier, ExecutionParameters, Workspace
from ballista_sdk.bolts.factory import BoltFactory
from ballista_sdk.bolts.v1 import BoltV1Factory


def get_bolt_factory(api_version: str) -> BoltFactory:
    if api_version == "v1":
        return BoltV1Factory()

    raise ValueError()


def get_workspace() -> Workspace:
    """Get a Workspace, either one saved or a default."""

    # Default workspace
    workspace_yaml = {
        "local_environment": {
            "adapter": "docker-compose",
            "default_execution_parameters": {
                "external_service": {"host": "localhost"},
                "volume": {"type": "ballista"},
            },
        }
    }

    workspace_path = _get_ballista_path() / "workspace.yaml"
    if workspace_path.exists():
        with open(workspace_path) as f:
            workspace_yaml = yaml.safe_load(f)

    return Workspace.model_validate(workspace_yaml)


def get_local_bolt(artifact_names: list[str] | None = None) -> Bolt:
    """Get a Bolt from local path."""

    bolt_path = Path("ballista.yaml")
    if not bolt_path.exists():
        raise ValueError("No ballista.yaml")

    with open(bolt_path, "r") as f:
        ballista_yaml = yaml.safe_load(f)

    if ballista_yaml is None:
        raise ValueError()

    api_version = ballista_yaml.get("api_version")

    factory = get_bolt_factory(api_version=api_version)
    return factory.get_bolt(ballista_yaml)


def _get_ballista_path() -> Path:
    return Path.home() / ".ballista"


def get_local_default_bolts() -> list[Bolt]:
    """Loads default Bolts from home folder."""

    bolts = []

    ballista_folder = _get_ballista_path()
    defaults_yaml = ballista_folder / "defaults.yaml"
    if defaults_yaml.exists():
        with open(defaults_yaml) as f:
            for bolt_yaml in yaml.safe_load_all(f):
                api_version = bolt_yaml.get("api_version")

                factory = get_bolt_factory(api_version=api_version)
                bolt = factory.get_bolt(bolt_yaml)
                bolts.append(bolt)

    return bolts


@overload
async def get_local_environment(required: Literal[True]) -> EnvironmentWithAdapter: ...


@overload
async def get_local_environment(required: Literal[False] = False) -> EnvironmentWithAdapter | None: ...


async def get_local_environment(required: bool = False) -> EnvironmentWithAdapter | None:
    """Get a local Environment for development purposes."""

    workspace = get_workspace()

    local_environment_config = workspace.local_environment
    if local_environment_config is None:
        if required:
            raise ValueError("Local environment is not configured.")

        return None

    if local_environment_config.adapter == "docker-compose":
        # TODO: When we have registry support, we won't need this.
        # Load any local Bolts
        local_bolts = get_local_default_bolts()

        execution_parameters = ExecutionParameters(initial=local_environment_config.default_execution_parameters)
        adapter = DockerComposeInfrastructureAdapter(execution_parameters=execution_parameters, _bolts=local_bolts)

    elif local_environment_config.adapter == "kubernetes-api":
        adapter = KubernetesAPIInfrastructureAdapter()

    else:
        raise ValueError("Local environment misconfigured.")

    environment = Environment(name="local", tier=EnvironmentTier.DEVELOPMENT, title="Local")

    return environment, adapter


# TODO: Improve this when there are more adapters
async def get_remote_environments() -> list[EnvironmentWithAdapter]:
    workspace = get_workspace()

    # TODO: Explicit environments in workspace
    environments = []

    if workspace.kubeconfig_environments:
        # Read in remote Kubernetes environments
        adapter = KubernetesAPIInfrastructureAdapter()
        environments.extend([(e, adapter) for e in await adapter.list_environments()])

    return environments


async def get_available_environments(
    include_remotes: bool = False, environment_names: list[str] | None = None
) -> list[EnvironmentWithAdapter]:
    environments = []

    if local_environment := await get_local_environment():
        environments.append(local_environment)

    if include_remotes:
        environments.extend(await get_remote_environments())

    if environment_names:
        return [(environment, _) for environment, _ in environments if environment.name in environment_names]

    else:
        return environments


cli = AsyncTyper()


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
        if not artifact.build:
            continue

        image_name = f"{ballista_bolt.project}_{artifact.name}:{ballista_bolt.version}"
        path = os.getcwd()
        dockerfile = artifact.build.dockerfile or "Dockerfile"

        commands = ["docker", "build", "-t", image_name, "-f", dockerfile]
        if build_target := artifact.build.dockerfile_target:
            commands.extend(["--target", build_target])
        commands.append(path)

        # TODO: This needs to do more to properly build an artifact depending on type
        subprocess.run(commands)


@cli.command(short_help="Start local development environment.")
async def up(artifact_names: Annotated[list[str] | None, typer.Option("-a", "--artifact")] = None):
    bolt = get_local_bolt(artifact_names=artifact_names)
    environment, adapter = await get_local_environment(required=True)

    await adapter.interact(bolt=bolt, environment=environment)


@cli.command(short_help="Teardown local development environment.")
async def down(artifact_names: Annotated[list[str] | None, typer.Option("-a", "--artifact")] = None):
    bolt = get_local_bolt(artifact_names=artifact_names)
    environment, adapter = await get_local_environment(required=True)

    await adapter.remove(bolt=bolt, environment=environment)


@cli.command(short_help="Deploy to an environment.")
async def deploy(environment_name: str, allow_unknown_environment: bool = False):
    environments = await get_available_environments(include_remotes=True, environment_names=[environment_name])

    if not environments:
        print(f'Unknown environment "{environment_name}".')
        if allow_unknown_environment:
            environment = Environment(name=environment_name, tier=EnvironmentTier.DEVELOPMENT)
            # TODO: Figure this out
            adapter = KubernetesAPIInfrastructureAdapter()
        else:
            typer.Exit(1)
            return
    else:
        environment, adapter = environments[0]

    ballista_bolt = get_local_bolt()

    await adapter.deploy(bolt=ballista_bolt, environment=environment)


class GenerationTypes(StrEnum):
    SETTINGS = "settings"


@cli.command(short_help="generate files from ballista dependencies")
def generate(type: GenerationTypes):
    print("GENERATE")


@cli.command(short_help="Execute a command within an Artifact context.")
async def run(artifact_name: str):
    environment, adapter = await get_local_environment(required=True)
    bolt = get_local_bolt([artifact_name])

    artifacts = [a for a in bolt.artifacts if a.execution and a.name == artifact_name]
    if len(artifacts) == 0:
        raise ValueError("artifact_name not found")

    artifact = artifacts[0]
    # TODO: Get environment the artifact needs
    #


# @cli.command(short_help="Environment information")
# def env():
#     pass


list_cli = AsyncTyper(no_args_is_help=True)
cli.add_typer(list_cli, name="list", short_help="List stuff")


@list_cli.command("artifacts")
async def list_artifacts(
    project_names: Annotated[list[str] | None, typer.Option("--project", "-p", help="Specific project name.")] = None,
    artifact_names: Annotated[
        list[str] | None, typer.Option("--artifact", "-a", help="Specific artifact name.")
    ] = None,
    buildable: Annotated[bool | None, typer.Option("--buildable", help="Check if Artifact is buildable")] = None,
    executable: Annotated[bool | None, typer.Option("--executable", help="Check if Artifact is executable")] = None,
    environment_names: Annotated[
        list[str] | None, typer.Option("--environment", "-e", help="Specific environment name.")
    ] = None,
    include_remotes: Annotated[bool, typer.Option(help="Include remote environments.")] = False,
):
    table = prettytable.PrettyTable()
    table.align = "l"
    table.field_names = ["Environment", "Project", "Artifact", "Version"]

    environments = await get_available_environments(
        include_remotes=include_remotes, environment_names=environment_names
    )
    for environment, adapter in environments:
        for project_name, artifact_name, artifact_version in await adapter.list_artifacts(
            [environment],
            project_names=project_names,
            artifact_names=artifact_names,
            buildable=buildable,
            executable=executable,
        ):
            table.add_row([f"{environment.title} ({environment.name})", project_name, artifact_name, artifact_version])

    print(table.get_string())


@list_cli.command(name="artifact_types")
async def list_artifact_types(
    environment_names: Annotated[
        list[str] | None, typer.Option("--environment", "-e", help="Specific environment name.")
    ] = None,
    include_remotes: Annotated[bool, typer.Option(help="Include remote environments.")] = False,
):
    table = prettytable.PrettyTable()
    table.align = "l"
    table.field_names = ["Environment", "Artifact Type", "Configs"]

    environments = await get_available_environments(
        include_remotes=include_remotes, environment_names=environment_names
    )
    for environment, adapter in environments:
        for artifact_type in await adapter.list_artifact_types([environment]):
            table.add_row(
                [f"{environment.title} ({environment.name})", f"{artifact_type.title} ({artifact_type.name})", "NYI"],
                divider=True,
            )

    print(table.get_string())


@list_cli.command("environments")
async def list_environments(
    environment_names: Annotated[
        list[str] | None, typer.Option("--environment", "-e", help="Specific environment name.")
    ] = None,
    include_remotes: Annotated[bool, typer.Option(help="Include remote environments.")] = False,
):
    table = prettytable.PrettyTable()
    table.align = "l"
    table.field_names = ["Environment", "Tier", "Adapter"]

    environments = await get_available_environments(
        include_remotes=include_remotes, environment_names=environment_names
    )
    for environment, adapter in environments:
        table.add_row([f"{environment.title} ({environment.name})", environment.tier, adapter.name])

    print(table.get_string())


@list_cli.command("provided_resources")
async def list_provided_resources(
    project_names: Annotated[list[str] | None, typer.Option("--project", "-p", help="Specific project name.")] = None,
    artifact_names: Annotated[
        list[str] | None, typer.Option("--artifact", "-a", help="Specific artifact name.")
    ] = None,
    environment_names: Annotated[
        list[str] | None, typer.Option("--environment", "-e", help="Specific environment name.")
    ] = None,
    include_remotes: Annotated[bool, typer.Option(help="Include remote environments.")] = False,
):
    verbose = False

    table = prettytable.PrettyTable()
    table.align = "l"
    table.field_names = ["Environment", "Resource", "Configs", "Secrets", "Requirements"]

    environments = await get_available_environments(
        include_remotes=include_remotes, environment_names=environment_names
    )
    for environment, adapter in environments:
        for provided_resource, provider_artifact_reference in await adapter.list_provided_resources(
            [environment], project_names=project_names, artifact_names=artifact_names
        ):
            configs = None
            if provided_resource.configs:
                configs = prettytable.PrettyTable(align="l")
                configs.set_style(prettytable.TableStyle.PLAIN_COLUMNS)
                configs.header = False
                if verbose:
                    configs.add_rows(
                        [[f"{c.title} ({c.name})", c.description, c.shared] for c in provided_resource.configs]
                    )
                else:
                    configs.add_rows([[f"{c.title} ({c.name})"] for c in provided_resource.configs])

            secrets = None
            if provided_resource.secrets:
                secrets = prettytable.PrettyTable(align="l")
                secrets.set_style(prettytable.TableStyle.PLAIN_COLUMNS)
                secrets.header = False
                if verbose:
                    secrets.add_rows(
                        [[f"{s.title} ({s.name})", s.description, s.shared] for s in provided_resource.secrets]
                    )
                else:
                    secrets.add_rows([[f"{s.title} ({s.name})"] for s in provided_resource.secrets])

            requirements = None
            if provided_resource.requirements and provided_resource.requirements.properties:
                requirements = prettytable.PrettyTable(align="l")
                requirements.set_style(prettytable.TableStyle.PLAIN_COLUMNS)
                requirements.header = False
                if verbose:
                    requirements.add_rows(
                        [
                            [f"{req_property.title or req_name} ({req_name})", req_property.description]
                            for req_name, req_property in provided_resource.requirements.properties.items()
                        ]
                    )
                else:
                    requirements.add_rows(
                        [
                            [f"{req_property.title or req_name} ({req_name})"]
                            for req_name, req_property in provided_resource.requirements.properties.items()
                        ]
                    )

            table.add_row(
                [
                    f"{environment.title} ({environment.name})",
                    f"{provided_resource.title} ({provider_artifact_reference.project_name}:{provided_resource.name})",
                    configs,
                    secrets,
                    requirements,
                ],
                divider=True,
            )

    print(table.get_string())


@list_cli.command("provided_services", short_help="List all Provided Services.")
async def list_provided_services(
    project_names: Annotated[list[str] | None, typer.Option("--project", "-p", help="Specific project name.")] = None,
    artifact_names: Annotated[
        list[str] | None, typer.Option("--artifact", "-a", help="Specific artifact name.")
    ] = None,
    environment_names: Annotated[
        list[str] | None, typer.Option("--environment", "-e", help="Specific environment name.")
    ] = None,
    include_remotes: Annotated[bool, typer.Option(help="Include remote environments.")] = False,
):
    table = prettytable.PrettyTable()
    table.align = "l"
    table.field_names = ["Environment", "Project", "Artifact", "Service", "Type", "Port"]

    environments = await get_available_environments(
        include_remotes=include_remotes, environment_names=environment_names
    )
    for environment, adapter in environments:
        for provided_service, provider_artifact_reference in await adapter.list_provided_services(
            [environment], project_names=project_names, artifact_names=artifact_names
        ):
            if provided_service.grpc:
                service_type = "grpc"
                service_port = provided_service.grpc
            elif provided_service.http:
                service_type = "http"
                service_port = provided_service.http
            elif provided_service.tcp:
                service_type = "tcp"
                service_port = provided_service.tcp

            table.add_row(
                [
                    f"{environment.title} ({environment.name})",
                    provider_artifact_reference.project_name,
                    provider_artifact_reference.artifact_name,
                    provided_service.name,
                    service_type,
                    service_port,
                ]
            )

    print(table.get_string())


@list_cli.command("resources", short_help="List Resources and their statuses.")
async def list_resources(
    project_names: Annotated[list[str] | None, typer.Option("--project", "-p", help="Specific project name.")] = None,
    artifact_names: Annotated[
        list[str] | None, typer.Option("--artifact", "-a", help="Specific artifact name.")
    ] = None,
    environment_names: Annotated[
        list[str] | None, typer.Option("--environment", "-e", help="Specific environment name.")
    ] = None,
    include_remotes: Annotated[bool, typer.Option(help="Include remote environments.")] = False,
):
    table = prettytable.PrettyTable()
    table.align = "l"
    table.field_names = ["Environment", "Project", "Artifact", "Resource", "Status"]

    environments = await get_available_environments(
        include_remotes=include_remotes, environment_names=environment_names
    )
    for environment, adapter in environments:
        for artifact_reference, provided_resource_reference, resource_status in await adapter.list_resources(
            [environment], project_names=project_names, artifact_names=artifact_names
        ):
            table.add_row(
                [
                    f"{environment.title} ({environment.name})",
                    artifact_reference.project_name,
                    artifact_reference.artifact_name,
                    f"{provided_resource_reference.project_name}.{provided_resource_reference.resource_name}",
                    resource_status,
                ]
            )

    print(table.get_string())


@list_cli.command("services")
async def list_services(
    project_names: Annotated[list[str] | None, typer.Option("--project", "-p", help="Specific project name.")] = None,
    artifact_names: Annotated[
        list[str] | None, typer.Option("--artifact", "-a", help="Specific artifact name.")
    ] = None,
    environment_names: Annotated[
        list[str] | None, typer.Option("--environment", "-e", help="Specific environment name.")
    ] = None,
    include_remotes: Annotated[bool, typer.Option(help="Include remote environments.")] = False,
):
    table = prettytable.PrettyTable()
    table.align = "l"

    print(table.get_string())
