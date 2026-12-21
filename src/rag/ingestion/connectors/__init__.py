"""Connector registry (spec 008): one factory per source name in `configs/sources.yaml`.

Only `rag.ingestion` imports this package. Each factory gets the non-secret source config
and the credentials, and builds a connector that uses only its own values.
"""

from collections.abc import Callable

from rag.ingestion.base import Connector
from rag.ingestion.connectors.gdrive import GDriveConnector
from rag.ingestion.connectors.local import LocalConnector
from rag.ingestion.connectors.onedrive import OneDriveConnector
from rag.ingestion.settings import SourceCredentials, SourcesConfig
from rag.shared.settings import REPO_ROOT

Factory = Callable[[SourcesConfig, SourceCredentials], Connector]


def _local(sources: SourcesConfig, creds: SourceCredentials) -> Connector:
    cfg = sources.connectors.local
    return LocalConnector(REPO_ROOT / cfg.root, cfg.manifest)


def _gdrive(sources: SourcesConfig, creds: SourceCredentials) -> Connector:
    cfg = sources.connectors.gdrive
    return GDriveConnector(cfg.folder_id, creds.gdrive_service_account_file)


def _onedrive(sources: SourcesConfig, creds: SourceCredentials) -> Connector:
    cfg = sources.connectors.onedrive
    return OneDriveConnector(cfg.drive_id, cfg.folder_path, creds)


REGISTRY: dict[str, Factory] = {"local": _local, "gdrive": _gdrive, "onedrive": _onedrive}


def build(name: str, sources: SourcesConfig, creds: SourceCredentials) -> Connector:
    return REGISTRY[name](sources, creds)


__all__ = ["REGISTRY", "build"]
