from typing import Annotated

import prettytable
import typer
from async_typer import AsyncTyper

from .environments import get_available_environments

list_cli = AsyncTyper(no_args_is_help=True)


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
        async for project_name, artifact_name, artifact_version in adapter.list_artifacts(
            environment,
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
        async for artifact_type in adapter.list_artifact_types(environment):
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
    table.field_names = ["Environment", "Resource", "Requirements", "Configs", "Secrets", "Services"]

    environments = await get_available_environments(
        include_remotes=include_remotes, environment_names=environment_names
    )
    for environment, adapter in environments:
        async for provider_artifact_ref, provided_resource in adapter.list_provided_resources(
            environment, project_names=project_names, artifact_names=artifact_names
        ):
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

            configs = None
            if provided_resource.configs or provided_resource.linked.configs:
                configs = prettytable.PrettyTable(align="l")
                configs.set_style(prettytable.TableStyle.PLAIN_COLUMNS)
                configs.header = False
                if verbose:
                    configs.add_rows(
                        [[f"{c.title} ({c.name})", c.description, c.shared] for c in provided_resource.configs]
                    )
                else:
                    configs.add_rows([[f"{c.title} ({c.name})"] for c in provided_resource.configs])
                    configs.add_rows([[f"*{c}"] for c in provided_resource.linked.configs])

            secrets = None
            if provided_resource.secrets or provided_resource.linked.secrets:
                secrets = prettytable.PrettyTable(align="l")
                secrets.set_style(prettytable.TableStyle.PLAIN_COLUMNS)
                secrets.header = False
                if verbose:
                    secrets.add_rows(
                        [[f"{s.title} ({s.name})", s.description, s.shared] for s in provided_resource.secrets]
                    )
                else:
                    secrets.add_rows([[f"{s.title} ({s.name})"] for s in provided_resource.secrets])
                    secrets.add_rows([[f"*{s}"] for s in provided_resource.linked.secrets])

            services = None
            if provided_resource.linked.services:
                services = prettytable.PrettyTable(align="l")
                services.set_style(prettytable.TableStyle.PLAIN_COLUMNS)
                services.header = False
                if verbose:
                    pass
                else:
                    services.add_rows(
                        [
                            [f"*{s.project_name}.{s.artifact_name}.{s.service_name}"]
                            for s in provided_resource.linked.services
                        ]
                    )

            table.add_row(
                [
                    f"{environment.title} ({environment.name})",
                    f"{provided_resource.title} ({provider_artifact_ref.project_name}:{provided_resource.name})",
                    requirements,
                    configs,
                    secrets,
                    services,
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
    table.field_names = ["Environment", "Project", "Artifact", "Service", "Type", "Port", "Resolved Location"]

    environments = await get_available_environments(
        include_remotes=include_remotes, environment_names=environment_names
    )
    for environment, adapter in environments:
        provided_services = adapter.list_provided_services(
            environment, project_names=project_names, artifact_names=artifact_names
        )
        async for provider_artifact_ref, provided_service, location in provided_services:
            location_text = f"{location.host}:{location.port}{location.path or ''}" + (
                " (TLS)" if location.use_tls else ""
            )

            table.add_row(
                [
                    f"{environment.title} ({environment.name})",
                    provider_artifact_ref.project_name,
                    provider_artifact_ref.artifact_name,
                    provided_service.name,
                    provided_service.service_type,
                    provided_service.service_port,
                    location_text,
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
    table.field_names = ["Environment", "Project", "Artifact", "Resource Required"]

    environments = await get_available_environments(
        include_remotes=include_remotes, environment_names=environment_names
    )
    for environment, adapter in environments:
        resource_requirements = adapter.list_resource_requirements(
            environment, project_names=project_names, artifact_names=artifact_names
        )
        async for artifact_ref, provided_resource_ref in resource_requirements:
            table.add_row(
                [
                    f"{environment.title} ({environment.name})",
                    artifact_ref.project_name,
                    artifact_ref.artifact_name,
                    f"{provided_resource_ref.project_name}.{provided_resource_ref.resource_name}",
                ]
            )

    print(table.get_string())


@list_cli.command("connected_services", short_help="List connected Services.")
async def list_services_connected(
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
    table.field_names = ["Environment", "Project", "Artifact", "Service Connected"]

    environments = await get_available_environments(
        include_remotes=include_remotes, environment_names=environment_names
    )
    for environment, adapter in environments:
        service_requirements = adapter.list_service_requirements(
            environment, project_names=project_names, artifact_names=artifact_names
        )
        async for artifact_ref, provided_service_ref in service_requirements:
            table.add_row(
                [
                    f"{environment.title} ({environment.name})",
                    artifact_ref.project_name,
                    artifact_ref.artifact_name,
                    f"{provided_service_ref.project_name}.{provided_service_ref.artifact_name}.{provided_service_ref.service_name}",
                ]
            )

    print(table.get_string())
