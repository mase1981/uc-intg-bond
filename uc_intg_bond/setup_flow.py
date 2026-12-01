"""Bond setup flow."""

import logging
from typing import Any

from ucapi import RequestUserInput
from ucapi_framework import BaseSetupFlow

from uc_intg_bond.client import BondClient, BondError
from uc_intg_bond.config import BOND_DEVICE_ID, BondConfig

_LOG = logging.getLogger(__name__)


class BondSetupFlow(BaseSetupFlow[BondConfig]):
    def get_manual_entry_form(self, error: str = "") -> RequestUserInput:
        existing = self.selected_config_entry
        settings: list[dict[str, Any]] = []
        if error:
            settings.append(
                {
                    "id": "error",
                    "label": {"en": "Error"},
                    "field": {"label": {"value": {"en": error}}},
                }
            )
        settings += [
            {
                "id": "bond_ip",
                "label": {"en": "Bond IP Address"},
                "field": {"text": {"value": existing.host if existing else ""}},
            },
            {
                "id": "bond_pin",
                "label": {"en": "Bond PIN (4 digits, only if the hub is locked)"},
                "field": {"text": {"value": ""}},
            },
        ]
        return RequestUserInput({"en": "Bond Hub Configuration"}, settings)

    async def query_device(self, input_values: dict[str, Any]) -> BondConfig | RequestUserInput:
        host = str(input_values.get("bond_ip", "")).strip()
        pin = str(input_values.get("bond_pin", "")).strip()
        if not host:
            return self.get_manual_entry_form("Bond IP address is required.")

        client = BondClient(host)
        try:
            version = await client.get_version()
            token_info = await client.get_token()
            if token_info.get("locked") == 1:
                if not pin:
                    return self.get_manual_entry_form(
                        "The Bond hub is locked. Enter the PIN from the hub label, or power cycle "
                        "the hub (unplug and plug back in) and run setup again within 10 minutes."
                    )
                await client.unlock_with_pin(pin)
                token_info = await client.get_token()

            token = token_info.get("token")
            if not token:
                return self.get_manual_entry_form("Could not obtain a token from the Bond hub.")

            await client.close()
            client = BondClient(host, token)
            devices = await self._discover_devices(client)
        except BondError as err:
            _LOG.error("Bond setup failed: %s", err)
            return self.get_manual_entry_form(f"Cannot set up the Bond hub at {host}: {err}")
        finally:
            await client.close()

        return BondConfig(
            identifier=BOND_DEVICE_ID,
            name=str(version.get("make") or "Bond"),
            host=host,
            token=token,
            devices=devices,
        )

    @staticmethod
    async def _discover_devices(client: BondClient) -> dict[str, dict[str, Any]]:
        devices: dict[str, dict[str, Any]] = {}
        try:
            listing = await client.get_devices()
        except BondError as err:
            _LOG.warning("Could not list Bond devices: %s", err)
            return devices
        for device_id in listing:
            if device_id.startswith("_"):
                continue
            try:
                detail = await client.get_device(device_id)
            except BondError as err:
                _LOG.warning("Failed to get info for device %s: %s", device_id, err)
                continue
            devices[device_id] = {
                "name": detail.get("name", f"Device {device_id}"),
                "type": detail.get("type", "Unknown"),
                "actions": detail.get("actions", []),
                "location": detail.get("location", ""),
            }
        return devices
