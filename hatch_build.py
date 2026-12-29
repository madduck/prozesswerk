"""Leave the commands of a checkout out of the published wheel."""

from typing import Any

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class CheckoutCommands(BuildHookInterface):
    """Drop the commands that import `scripts`, which only a checkout has."""

    def initialize(self, version: str, build_data: dict[str, Any]) -> None:
        """Keep every command in an editable install, and only `pwk` elsewhere."""
        if version == "editable":
            return
        commands = self.metadata.core.scripts
        for name, target in list(commands.items()):
            if target.startswith("scripts."):
                del commands[name]
