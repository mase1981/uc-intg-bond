"""Configuration for the Bond integration."""

import json
import logging
import os
import shutil
from dataclasses import dataclass, field
from typing import Any

from ucapi_framework import BaseConfigManager, get_config_path

_LOG = logging.getLogger(__name__)

BOND_DEVICE_ID = "bond"
_CONFIG_FILE = "config.json"


@dataclass
class BondConfig:
    identifier: str = BOND_DEVICE_ID
    name: str = "Bond"
    host: str = ""
    token: str = ""
    polling_interval: int = 30
    devices: dict[str, dict[str, Any]] = field(default_factory=dict)


class BondConfigManager(BaseConfigManager[BondConfig]):
    pass


def resolve_config_dir(api_dir: str) -> str:
    """Keep using the directory that already holds config.json from earlier versions."""
    if api_dir and os.path.isfile(os.path.join(api_dir, _CONFIG_FILE)):
        return api_dir
    return get_config_path(api_dir)


def migrate_legacy_config(config_dir: str) -> None:
    """Convert the pre-1.1.0 flat config.json into the framework device list."""
    path = os.path.join(config_dir, _CONFIG_FILE)
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return
    if not isinstance(data, dict):
        return

    host = str(data.get("bond_ip") or "").strip()
    token = str(data.get("bond_token") or "")
    devices = data.get("devices")
    migrated: list[dict[str, Any]] = []
    if host and token:
        try:
            interval = max(10, min(300, int(data.get("polling_interval", 30))))
        except (TypeError, ValueError):
            interval = 30
        migrated.append(
            {
                "identifier": BOND_DEVICE_ID,
                "name": str(data.get("bond_name") or "Bond"),
                "host": host,
                "token": token,
                "polling_interval": interval,
                "devices": devices if isinstance(devices, dict) else {},
            }
        )

    try:
        backup = path + ".v1.bak"
        if not os.path.exists(backup):
            shutil.copy2(path, backup)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(migrated, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        _LOG.info("Migrated legacy configuration (%d hub)", len(migrated))
    except OSError as err:
        _LOG.error("Could not migrate legacy configuration: %s", err)
