"""Bond integration driver."""

from ucapi_framework import BaseIntegrationDriver

from uc_intg_bond.config import BOND_DEVICE_ID, BondConfig
from uc_intg_bond.device import BondDevice
from uc_intg_bond.remote import REMOTE_ENTITY_ID, BondRemote


class BondDriver(BaseIntegrationDriver[BondDevice, BondConfig]):
    def __init__(self) -> None:
        super().__init__(
            device_class=BondDevice,
            entity_classes=[BondRemote],
            driver_id="uc_intg_bond",
        )

    def device_from_entity_id(self, entity_id: str) -> str | None:
        if entity_id == REMOTE_ENTITY_ID:
            return BOND_DEVICE_ID
        return super().device_from_entity_id(entity_id)

    def entity_type_from_entity_id(self, entity_id: str) -> str | None:
        if entity_id == REMOTE_ENTITY_ID:
            return "remote"
        return super().entity_type_from_entity_id(entity_id)

    def sub_device_from_entity_id(self, entity_id: str) -> str | None:
        if entity_id == REMOTE_ENTITY_ID:
            return None
        return super().sub_device_from_entity_id(entity_id)
