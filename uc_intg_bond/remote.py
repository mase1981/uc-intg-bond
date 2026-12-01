"""Bond remote entity."""

import asyncio
import logging
import time
from typing import Any, Dict, List, Optional, Union

from ucapi import StatusCodes
from ucapi.remote import Attributes, Commands, Features, States
from ucapi.ui import Buttons, Size, UiPage, create_btn_mapping, create_ui_text
from ucapi_framework import RemoteEntity

from uc_intg_bond.config import BondConfig
from uc_intg_bond.device import BondDevice

_LOG = logging.getLogger(__name__)

REMOTE_ENTITY_ID = "bond_remote_main"


class BondRemote(RemoteEntity):
    def __init__(self, device_config: BondConfig, device: BondDevice) -> None:
        self._device = device
        self._device_throttle: dict[str, float] = {}
        self._global_throttle = 0.0
        self._discovered_devices = device_config.devices
        _LOG.info("Creating remote with %d discovered devices", len(self._discovered_devices))

        simple_commands = self._generate_simple_commands()
        super().__init__(
            REMOTE_ENTITY_ID,
            {"en": "Bond Remote"},
            [Features.ON_OFF, Features.SEND_CMD],
            {Attributes.STATE: States.UNKNOWN},
            simple_commands=simple_commands,
            button_mapping=self._generate_button_mapping(),
            ui_pages=self._create_ui_pages(),
            cmd_handler=self.cmd_handler,
        )
        self.subscribe_to_device(device)

    async def sync_state(self) -> None:
        if self._device.state == "UNAVAILABLE":
            self.update({Attributes.STATE: States.UNAVAILABLE})
            return
        self.update({Attributes.STATE: States.ON if self._device.remote_on else States.OFF})

    def _generate_simple_commands(self) -> List[str]:
        """Generate simple commands based on discovered devices."""
        commands = []

        if not self._discovered_devices:
            return ["NO_DEVICES"]

        for device_id, device_info in self._discovered_devices.items():
            device_name = device_info.get("name", f"Device_{device_id}")
            device_actions = device_info.get("actions", [])

            clean_name = self._clean_command_name(device_name)

            for action in device_actions:
                cmd = f"{clean_name}_{action}".upper()
                commands.append(cmd)

        if len(self._discovered_devices) > 1:
            commands.extend(["ALL_ON", "ALL_OFF", "ALL_TOGGLE"])

        return sorted(list(set(commands)))

    def _clean_command_name(self, name: str) -> str:
        """Clean a name for use in command generation."""
        cleaned = "".join(c if c.isalnum() else "_" for c in name.upper())
        while "__" in cleaned:
            cleaned = cleaned.replace("__", "_")
        return cleaned.strip("_")

    def _generate_button_mapping(self) -> List[dict]:
        """Generate physical button mappings based on devices."""
        mappings = []

        if not self._discovered_devices:
            return mappings

        primary_device = self._find_primary_device()
        if primary_device:
            device_name = self._clean_command_name(primary_device.get("name", "Device"))
            actions = primary_device.get("actions", [])

            if "TogglePower" in actions:
                cmd = f"{device_name}_TOGGLEPOWER"
                mappings.append(create_btn_mapping(Buttons.POWER, cmd))
            elif "TurnOn" in actions:
                cmd = f"{device_name}_TURNON"
                mappings.append(create_btn_mapping(Buttons.POWER, cmd))

        speed_device = self._find_device_with_actions(["IncreaseSpeed", "DecreaseSpeed"])
        if speed_device:
            device_name = self._clean_command_name(speed_device.get("name", "Device"))
            if "IncreaseSpeed" in speed_device.get("actions", []):
                mappings.append(create_btn_mapping(Buttons.VOLUME_UP, f"{device_name}_INCREASESPEED"))
            if "DecreaseSpeed" in speed_device.get("actions", []):
                mappings.append(create_btn_mapping(Buttons.VOLUME_DOWN, f"{device_name}_DECREASESPEED"))

        return mappings

    def _find_primary_device(self) -> Dict[str, Any]:
        """Find the primary device for main controls."""
        priority_types = ["CF", "FP", "LT", "MS", "GX", "BD"]

        for device_type in priority_types:
            for device_info in self._discovered_devices.values():
                if device_info.get("type") == device_type:
                    return device_info

        return next(iter(self._discovered_devices.values())) if self._discovered_devices else {}

    def _find_device_with_actions(self, target_actions: List[str]) -> Dict[str, Any]:
        """Find a device that has any of the specified actions."""
        for device_info in self._discovered_devices.values():
            device_actions = device_info.get("actions", [])
            if any(action in device_actions for action in target_actions):
                return device_info
        return {}

    def _create_ui_pages(self) -> List[UiPage]:
        """Create UI pages - one main overview + one page per device."""
        pages = []

        if not self._discovered_devices:
            main_page = UiPage(page_id="main", name="No Devices", grid=Size(4, 6))
            main_page.add(create_ui_text("No devices found", 0, 0, Size(4, 1)))
            pages.append(main_page)
            return pages

        main_page = self._create_main_overview_page()
        pages.append(main_page)

        for device_id, device_info in self._discovered_devices.items():
            device_page = self._create_device_page(device_id, device_info)
            if device_page:
                pages.append(device_page)

        return pages

    def _create_main_overview_page(self) -> UiPage:
        """Create the main overview page with device names above status buttons."""
        main_page = UiPage(page_id="main", name="Bond Devices", grid=Size(4, 6))

        main_page.add(create_ui_text("Bond Hub Connected", 0, 0, Size(4, 1)))

        x, y = 0, 1
        device_count = 0

        for device_id, device_info in self._discovered_devices.items():
            if y >= 4:
                break

            device_name = device_info.get("name", f"Device {device_id}")
            actions = device_info.get("actions", [])

            primary_action = self._get_primary_action(actions)

            if primary_action:
                clean_name = self._clean_command_name(device_name)
                cmd = f"{clean_name}_{primary_action}".upper()

                display_name = device_name[:10] if len(device_name) > 10 else device_name
                main_page.add(create_ui_text(display_name, x, y, Size(2, 1)))

                status_text = self._get_device_status_text(device_id, primary_action)
                main_page.add(create_ui_text(status_text, x, y + 1, Size(2, 1), cmd))

                x += 2
                if x >= 4:
                    x = 0
                    y += 3

                device_count += 1

        if len(self._discovered_devices) > 1:
            if y < 5:
                main_page.add(create_ui_text("All On", 0, 5, Size(2, 1), "ALL_ON"))
                main_page.add(create_ui_text("All Off", 2, 5, Size(2, 1), "ALL_OFF"))

        return main_page

    def _get_device_status_text(self, device_id: str, primary_action: str) -> str:
        """Get current status text for device based on primary action."""
        if "toggle" in primary_action.lower():
            return "Toggle"
        elif "turnon" in primary_action.lower():
            return "Turn On"
        elif "turnoff" in primary_action.lower():
            return "Turn Off"
        else:
            return "Control"

    def _create_device_page(self, device_id: str, device_info: Dict[str, Any]) -> UiPage:
        """Create a dedicated page for a specific device with clear text labels."""
        device_name = device_info.get("name", f"Device {device_id}")
        device_type = device_info.get("type", "")
        actions = device_info.get("actions", [])
        clean_name = self._clean_command_name(device_name)

        page = UiPage(
            page_id=f"device_{device_id}",
            name=device_name,
            grid=Size(4, 6)
        )

        page.add(create_ui_text(device_name, 0, 0, Size(4, 1)))

        action_groups = self._group_actions_by_type(actions)

        x, y = 0, 1

        power_actions = action_groups.get("power", [])
        for action in power_actions[:4]:
            if x >= 4:
                break
            cmd = f"{clean_name}_{action}".upper()
            button_text = self._get_action_button_text(action)

            page.add(create_ui_text(button_text, x, y, Size(1, 1), cmd))
            x += 1

        if power_actions:
            x, y = 0, 2

        level_actions = action_groups.get("level", [])
        for action in level_actions:
            if y >= 5:
                break
            cmd = f"{clean_name}_{action}".upper()
            button_text = self._get_action_button_text(action)

            page.add(create_ui_text(button_text, x, y, Size(1, 1), cmd))

            x += 1
            if x >= 4:
                x = 0
                y += 1

        light_actions = action_groups.get("light", [])
        if light_actions and y < 6:
            if x > 0:
                x = 0
                y += 1

            for action in light_actions:
                if y >= 6:
                    break
                cmd = f"{clean_name}_{action}".upper()
                button_text = self._get_action_button_text(action)

                page.add(create_ui_text(button_text, x, y, Size(1, 1), cmd))

                x += 1
                if x >= 4:
                    x = 0
                    y += 1

        other_actions = action_groups.get("other", [])
        for action in other_actions:
            if y >= 6:
                break
            cmd = f"{clean_name}_{action}".upper()
            button_text = self._get_action_button_text(action)

            if x >= 4:
                x = 0
                y += 1
                if y >= 6:
                    break

            page.add(create_ui_text(button_text, x, y, Size(1, 1), cmd))
            x += 1

        return page

    def _get_action_button_text(self, action: str) -> str:
        """Get clear button text for an action."""
        action_lower = action.lower()

        if action_lower == "turnon":
            return "Turn On"
        elif action_lower == "turnoff":
            return "Turn Off"
        elif action_lower == "togglepower":
            return "Power"
        elif action_lower == "toggle" and "light" not in action_lower:
            return "Toggle"

        elif action_lower == "turnlighton":
            return "Light On"
        elif action_lower == "turnlightoff":
            return "Light Off"
        elif action_lower == "togglelight":
            return "Light"

        elif action_lower == "increasespeed":
            return "Speed +"
        elif action_lower == "decreasespeed":
            return "Speed -"
        elif action_lower == "setspeed":
            return "Set Speed"
        elif action_lower == "increaseflame":
            return "Flame +"
        elif action_lower == "decreaseflame":
            return "Flame -"
        elif action_lower == "setflame":
            return "Set Flame"
        elif action_lower == "increasebright" or action_lower == "increasebrightness":
            return "Bright +"
        elif action_lower == "decreasebright" or action_lower == "decreasebrightness":
            return "Bright -"
        elif action_lower == "setbrightness":
            return "Set Bright"

        elif action_lower == "toggledirection":
            return "Direction"
        elif action_lower == "setdirection":
            return "Set Dir"
        elif action_lower == "settimer":
            return "Timer"
        elif action_lower == "stop":
            return "Stop"
        elif action_lower == "hold":
            return "Hold"
        elif action_lower == "preset":
            return "Preset"
        elif action_lower == "open":
            return "Open"
        elif action_lower == "close":
            return "Close"
        else:
            cleaned = action.replace("Toggle", "").replace("Turn", "").replace("Set", "").replace("Increase", "+").replace("Decrease", "-")
            return cleaned[:8]

    def _group_actions_by_type(self, actions: List[str]) -> Dict[str, List[str]]:
        """Group actions by their type for better UI organization."""
        groups = {
            "power": [],
            "level": [],
            "light": [],
            "other": []
        }

        for action in actions:
            action_lower = action.lower()

            if any(keyword in action_lower for keyword in ["power", "turnon", "turnoff", "toggle"]) and "light" not in action_lower:
                groups["power"].append(action)
            elif any(keyword in action_lower for keyword in ["speed", "flame", "brightness", "increase", "decrease", "set"]) and "light" not in action_lower:
                groups["level"].append(action)
            elif "light" in action_lower:
                groups["light"].append(action)
            else:
                groups["other"].append(action)

        return groups

    def _get_device_icon(self, device_type: str) -> str:
        """Get appropriate icon for device type."""
        type_icons = {
            "CF": "uc:fan",
            "FP": "uc:fire",
            "LT": "uc:lightbulb",
            "MS": "uc:window",
            "GX": "uc:remote",
            "BD": "uc:settings",
        }
        return type_icons.get(device_type, "uc:remote")

    def _get_primary_action(self, actions: List[str]) -> str:
        """Get the primary action for a device."""
        priority_actions = ["TogglePower", "TurnOn", "TurnOff", "Toggle"]

        for priority_action in priority_actions:
            if priority_action in actions:
                return priority_action

        return actions[0] if actions else None

    async def _check_throttle(self, device_id: str) -> bool:
        current_time = time.monotonic()
        if current_time - self._global_throttle < 0.1:
            _LOG.debug("Global throttle active - 100ms between commands")
            return False
        last_time = self._device_throttle.get(device_id, 0.0)
        if current_time - last_time < 0.3:
            _LOG.debug("Device %s throttle active - 300ms between device commands", device_id)
            return False
        self._global_throttle = current_time
        self._device_throttle[device_id] = current_time
        return True

    async def cmd_handler(self, entity: Any, cmd_id: str, params: dict[str, Any] | None) -> StatusCodes:
        _LOG.info("Remote command: %s %s", cmd_id, params)
        params = params or {}

        if not self._device.has_token:
            _LOG.warning("Bond client not configured")
            return StatusCodes.SERVICE_UNAVAILABLE

        try:
            if cmd_id == Commands.ON:
                self._device.set_remote_power(True)
                return StatusCodes.OK
            if cmd_id == Commands.OFF:
                self._device.set_remote_power(False)
                return StatusCodes.OK
            if cmd_id == Commands.TOGGLE:
                self._device.set_remote_power(not self._device.remote_on)
                return StatusCodes.OK
            if cmd_id == Commands.SEND_CMD:
                if "command" not in params:
                    _LOG.error("No command parameter provided")
                    return StatusCodes.BAD_REQUEST
                commands = [str(params["command"])] * max(1, int(params.get("repeat", 1) or 1))
            elif cmd_id == Commands.SEND_CMD_SEQUENCE:
                sequence = params.get("sequence", [])
                items = sequence.split(",") if isinstance(sequence, str) else list(sequence or [])
                commands = [str(item).strip() for item in items]
            else:
                _LOG.info("Unsupported remote command: %s", cmd_id)
                return StatusCodes.NOT_IMPLEMENTED

            delay = max(int(params.get("delay", 0) or 0) / 1000, 0.35)
            for index, command in enumerate(commands):
                if not await self._execute_bond_command(command):
                    return StatusCodes.SERVER_ERROR
                if index < len(commands) - 1:
                    await asyncio.sleep(delay)
            return StatusCodes.OK
        except Exception as e:
            _LOG.error("Error handling remote command %s: %s", cmd_id, e, exc_info=True)
            return StatusCodes.SERVER_ERROR

    async def _execute_bond_command(self, command: str) -> bool:
        try:
            if not self._discovered_devices:
                _LOG.error("No discovered devices available")
                return False
            if command == "NO_DEVICES":
                _LOG.warning("No devices command - cannot execute")
                return False
            if command.startswith("ALL_"):
                return await self._execute_global_command(command)
            return await self._execute_device_command(command)
        except Exception as e:
            _LOG.error("Error executing Bond command %s: %s", command, e, exc_info=True)
            return False

    async def _execute_global_command(self, command: str) -> bool:
        """Execute a global command on all compatible devices."""
        action_map = {
            "ALL_ON": "TurnOn",
            "ALL_OFF": "TurnOff",
            "ALL_TOGGLE": "TogglePower"
        }

        bond_action = action_map.get(command)
        if not bond_action:
            _LOG.error(f"Unknown global command: {command}")
            return False

        success_count = 0
        tasks = []

        for device_id, device_info in self._discovered_devices.items():
            actions = device_info.get("actions", [])
            if bond_action in actions:
                task = self._execute_device_action_safe(device_id, bond_action, device_info.get('name'))
                tasks.append(task)

        if tasks:
            results = await asyncio.gather(*tasks, return_exceptions=True)
            success_count = sum(1 for result in results if result is True)

        _LOG.info(f"Global command {command} executed on {success_count}/{len(tasks)} devices")
        return success_count > 0

    async def _execute_device_action_safe(self, device_id: str, action: str, device_name: str) -> bool:
        """Safely execute an action on a device with error handling."""
        try:
            device_success = await self._device.execute_action(device_id, action)
            if device_success:
                _LOG.info(f"Executed {action} on device {device_name}")
                return True
            else:
                _LOG.warning(f"Failed to execute {action} on device {device_name}")
                return False
        except Exception as e:
            _LOG.error(f"Error executing {action} on device {device_name}: {e}")
            return False

    async def _execute_device_command(self, command: str) -> bool:
        """Execute a command on a specific device."""
        success = False

        for device_id, device_info in self._discovered_devices.items():
            device_name = device_info.get("name", f"Device_{device_id}")
            device_prefix = self._clean_command_name(device_name)

            if command.startswith(device_prefix + "_"):
                if not await self._check_throttle(device_id):
                    _LOG.debug(f"Command {command} throttled for device {device_name}")
                    return True

                action_part = command[len(device_prefix)+1:]
                _LOG.debug(f"Device: {device_name}, Prefix: {device_prefix}, Action: {action_part}")

                available_actions = device_info.get("actions", [])
                bond_action_result = self._map_ui_action_to_bond_action(action_part, available_actions)

                if bond_action_result:
                    bond_action = bond_action_result
                    argument = None

                    if isinstance(bond_action_result, tuple):
                        bond_action, argument = bond_action_result
                    else:
                        argument = self._get_default_argument(bond_action, device_info)

                    try:
                        _LOG.info(f"Executing Bond API call: device_id={device_id}, action={bond_action}, argument={argument}")
                        device_success = await self._device.execute_action(device_id, bond_action, argument)
                        if device_success:
                            success = True
                            _LOG.info(f"Successfully executed {bond_action} on device {device_info.get('name')}")
                        else:
                            _LOG.error(f"Bond API returned failure for {bond_action} on device {device_info.get('name')}")
                    except Exception as e:
                        _LOG.error(f"Exception executing {bond_action} on device {device_info.get('name')}: {e}", exc_info=True)
                    break
                else:
                    _LOG.error(f"Could not map action '{action_part}' to any Bond action for device {device_name}")
                    _LOG.debug(f"Available actions for {device_name}: {available_actions}")

        if not success:
            _LOG.warning(f"Could not execute command: {command}")

        return success

    def _get_default_argument(self, bond_action: str, device_info: Dict[str, Any]) -> Optional[Union[int, str]]:
        """Get default argument for actions that require them."""
        device_type = device_info.get("type", "")

        if bond_action == "SetSpeed":
            return 3
        elif bond_action == "IncreaseSpeed":
            return 1
        elif bond_action == "DecreaseSpeed":
            return 1
        elif bond_action == "SetFlame":
            return 50
        elif bond_action == "IncreaseFlame":
            return 10
        elif bond_action == "DecreaseFlame":
            return 10
        elif bond_action == "SetBrightness":
            return 75
        elif bond_action == "IncreaseBrightness" or bond_action == "IncreaseBright":
            return 10
        elif bond_action == "DecreaseBrightness" or bond_action == "DecreaseBright":
            return 10
        elif bond_action == "SetDirection":
            return 1
        elif bond_action == "SetTimer":
            return 60

        return None

    def _map_ui_action_to_bond_action(self, ui_action: str, available_actions: List[str] = None) -> Optional[Union[str, tuple]]:
        """Map UI action to Bond API action."""
        if available_actions is None:
            available_actions = set()
            for device_info in self._discovered_devices.values():
                available_actions.update(device_info.get("actions", []))
            available_actions = list(available_actions)

        _LOG.debug(f"Mapping UI action '{ui_action}' from available actions: {available_actions}")

        if ui_action in available_actions:
            _LOG.debug(f"Direct match found: {ui_action}")
            return ui_action

        action_map = {
            "TURNON": "TurnOn",
            "TURNOFF": "TurnOff",
            "TOGGLEPOWER": "TogglePower",
            "TOGGLE": "TogglePower",
            "TURNLIGHTON": "TurnLightOn",
            "TURNLIGHTOFF": "TurnLightOff",
            "TOGGLELIGHT": "ToggleLight",
            "INCREASESPEED": "IncreaseSpeed",
            "DECREASESPEED": "DecreaseSpeed",
            "SETSPEED": "SetSpeed",
            "INCREASEFLAME": "IncreaseFlame",
            "DECREASEFLAME": "DecreaseFlame",
            "SETFLAME": "SetFlame",
            "INCREASEBRIGHT": "IncreaseBrightness",
            "DECREASEBRIGHT": "DecreaseBrightness",
            "SETBRIGHTNESS": "SetBrightness",
            "SETTIMER": "SetTimer",
            "SETDIRECTION": "SetDirection",
            "TOGGLEDIRECTION": "ToggleDirection",
            "STOP": "Stop"
        }

        mapped = action_map.get(ui_action)
        if mapped and mapped in available_actions:
            _LOG.debug(f"Mapped action found: {ui_action} -> {mapped}")
            return mapped

        ui_lower = ui_action.lower()
        for bond_action in available_actions:
            if ui_lower in bond_action.lower() or bond_action.lower() in ui_lower:
                _LOG.debug(f"Partial match found: {ui_action} -> {bond_action}")
                return bond_action

        _LOG.warning(f"Could not map UI action '{ui_action}' to any available Bond action: {available_actions}")
        return None
