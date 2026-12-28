from pathlib import Path
from typing import Literal, overload

import yaml
from ballista_sdk.adapters import EnvironmentWithAdapter
from ballista_sdk.adapters.docker_compose import DockerComposeInfrastructureAdapter
from ballista_sdk.adapters.kubernetes import KubernetesAPIInfrastructureAdapter
from ballista_sdk.api.v1 import Bolt, ExecutionParameters, Workspace
from ballista_sdk.api.v1.workspace import LocalEnvironmentConfiguration
from ballista_sdk.bolts.factory import BoltFactory
from ballista_sdk.bolts.v1 import BoltV1Factory


def _get_bolt_factory(api_version: str) -> BoltFactory:
    if api_version == "v1":
        return BoltV1Factory()

    raise ValueError()


def get_local_bolt(artifact_names: list[str] | None = None) -> Bolt:
    """Get a Bolt from local path."""
    bolt_path = Path("ballista.yaml")
    if not bolt_path.exists():
        raise ValueError("No ballista.yaml")

    with open(bolt_path) as f:
        ballista_yaml = yaml.safe_load(f)

    if ballista_yaml is None:
        raise ValueError()

    api_version = ballista_yaml.get("api_version")

    factory = _get_bolt_factory(api_version=api_version)
    bolt = factory.get_bolt(ballista_yaml)

    if artifact_names:
        return Bolt(
            artifacts=[artifact for artifact in bolt.artifacts if artifact.name in artifact_names],
            project=bolt.project,
            provides=bolt.provides,
            version=bolt.version,
        )

    return bolt


def _get_ballista_path() -> Path:
    return Path.home() / ".ballista"


def _get_workspace() -> Workspace:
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


@overload
async def get_local_environment(required: Literal[True]) -> EnvironmentWithAdapter: ...


@overload
async def get_local_environment(required: Literal[False] = False) -> EnvironmentWithAdapter | None: ...


async def get_local_environment(required: bool = False) -> EnvironmentWithAdapter | None:
    """Get a local Environment for development purposes."""
    workspace = _get_workspace()

    local_environment_config = workspace.local_environment
    if local_environment_config is None:
        if required:
            raise ValueError("Local environment is not configured.")

        return None

    if local_environment_config.adapter == "docker-compose":
        adapter = _get_docker_compose_adapter(local_environment_config)

    elif local_environment_config.adapter == "kubernetes-api":
        adapter = KubernetesAPIInfrastructureAdapter()

    else:
        raise ValueError("Local environment misconfigured.")

    return adapter.get_development_environment("local", "Local Development"), adapter


# TODO: Improve this when there are more adapters
async def _get_remote_environments() -> list[EnvironmentWithAdapter]:
    workspace = _get_workspace()

    # TODO: Explicit environments in workspace
    environments = []

    if workspace.kubeconfig_environments:
        # Read in remote Kubernetes environments
        adapter = KubernetesAPIInfrastructureAdapter()
        environments.extend([(e, adapter) async for e in adapter.list_environments()])

    return environments


async def get_available_environments(
    include_remotes: bool = False, environment_names: list[str] | None = None
) -> list[EnvironmentWithAdapter]:
    environments = []

    if local_environment := await get_local_environment():
        environments.append(local_environment)

    if include_remotes:
        environments.extend(await _get_remote_environments())

    if environment_names:
        return [(environment, _) for environment, _ in environments if environment.name in environment_names]

    else:
        return environments


def _get_local_default_bolts() -> list[Bolt]:
    """Load default Bolts from home folder."""
    bolts = []

    ballista_folder = _get_ballista_path()
    defaults_yaml = ballista_folder / "defaults.yaml"
    if defaults_yaml.exists():
        with open(defaults_yaml) as f:
            for bolt_yaml in yaml.safe_load_all(f):
                api_version = bolt_yaml.get("api_version")

                factory = _get_bolt_factory(api_version=api_version)
                bolt = factory.get_bolt(bolt_yaml)
                bolts.append(bolt)

    return bolts


def _get_docker_compose_adapter(local_environment_config: LocalEnvironmentConfiguration):
    # TODO: When we have registry support, we won't need this.
    # Load any local Bolts
    local_bolts = _get_local_default_bolts()

    execution_parameters = ExecutionParameters(initial=local_environment_config.default_execution_parameters)
    adapter = DockerComposeInfrastructureAdapter(execution_parameters=execution_parameters, _bolts=local_bolts)
    return adapter
