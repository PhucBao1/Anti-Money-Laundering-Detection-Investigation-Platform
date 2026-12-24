"""What every task container needs: the checkout's host path, the network and credentials.

DockerOperator starts containers through the host's Docker daemon, so bind mounts take host
paths. Compose passes all of these from .env.
"""
import os

from docker.types import Mount

NETWORK = os.getenv("PLATFORM_NETWORK", "fincrime-platform")
WORKSPACE = "/opt/workspace"
PYTHONPATH = f"{WORKSPACE}:{WORKSPACE}/libs/fincrime_core/src"


def bind(directory: str, read_only: bool = True) -> Mount:
    """Mount a directory of the checkout at the same place under /opt/workspace."""
    return Mount(source=f"{os.environ['PLATFORM_HOST_ROOT']}/{directory}",
                 target=f"{WORKSPACE}/{directory}", type="bind", read_only=read_only)


def feast_registry() -> Mount:
    """The volume the scoring API reads the Feast registry from."""
    return Mount(source=os.environ["FEAST_REGISTRY_VOLUME"],
                 target=f"{WORKSPACE}/ml/feature_repo/data", type="volume")


def lakehouse_environment() -> dict[str, str]:
    """Credentials for the Iceberg catalog and its object store."""
    return {
        "AWS_ACCESS_KEY_ID": os.environ["S3_ACCESS_KEY"],
        "AWS_SECRET_ACCESS_KEY": os.environ["S3_SECRET_KEY"],
        "AWS_REGION": "us-east-1",
        "S3_ENDPOINT": "http://object-store:8333",
        "ICEBERG_JDBC_USER": os.environ["CATALOG_DB_USER"],
        "ICEBERG_JDBC_PASSWORD": os.environ["CATALOG_DB_PASSWORD"],
        "PYTHONPATH": PYTHONPATH,
    }
