"""The three AURIX permission levels.

LEVEL 1  AUTONOMOUS              runs immediately (research, calculations, reading approved data)
LEVEL 2  CONFIRMATION_REQUIRED   pauses until the owner approves (messages, file changes, devices)
LEVEL 3  EXPLICIT_AUTHORIZATION  pauses until the owner approves AND types an authorization phrase
                                 (money, contracts, account changes, deleting important data)

The level belongs to the tool definition, never to the model's request: a model cannot lower it.
"""

from __future__ import annotations

from enum import IntEnum


class PermissionLevel(IntEnum):
    AUTONOMOUS = 1
    CONFIRMATION_REQUIRED = 2
    EXPLICIT_AUTHORIZATION = 3


def requires_approval(level: PermissionLevel) -> bool:
    return level >= PermissionLevel.CONFIRMATION_REQUIRED


def authorization_phrase(tool_name: str) -> str:
    """The exact text the owner must type to authorize a level-3 action."""
    return f"AUTHORIZE {tool_name}"


def check_authorization(level: PermissionLevel, tool_name: str, confirmation: str | None) -> bool:
    if level < PermissionLevel.EXPLICIT_AUTHORIZATION:
        return True
    return (confirmation or "").strip() == authorization_phrase(tool_name)
