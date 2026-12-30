"""Opt-in gating for MahanAI's optional, high-privilege features.

The default install is a lean coding agent. These features ship in the same
wheel but are **never imported or activated** unless the user opts in:

``plugins``   ``.mmd`` / ``.mai`` plugin store and loader (``python-intercept``,
              ``pytknwd``), signature/audit tooling, ``/store`` and ``/plugin-*``.
``google``    The Google Workspace OAuth integration (``/google-ecosystem``).
``interact``  ``/interact`` computer control (needs ``pip install mahanai[interact]``).

Enable with ``/extras enable <name>`` or ``MAHANAI_EXTRAS=plugins,google``.
"""
from __future__ import annotations

import os

from mahanai.config import load_enabled_extras, save_enabled_extras

KNOWN_EXTRAS: dict[str, str] = {
    "plugins": "pip install 'mahanai[plugins]'",
    "google": "pip install 'mahanai[google]'",
    "interact": "pip install 'mahanai[interact]'",
}


def _env_extras() -> set[str]:
    raw = os.environ.get("MAHANAI_EXTRAS", "")
    return {p.strip().lower() for p in raw.split(",") if p.strip()}


def is_enabled(name: str) -> bool:
    """True if the user opted in via config or MAHANAI_EXTRAS."""
    return name in _env_extras() or name in load_enabled_extras()


def enable(name: str) -> None:
    if name not in KNOWN_EXTRAS:
        raise ValueError(f"unknown extra {name!r}; known: {', '.join(KNOWN_EXTRAS)}")
    save_enabled_extras([*load_enabled_extras(), name])


def disable(name: str) -> None:
    save_enabled_extras([e for e in load_enabled_extras() if e != name])


def disabled_message(name: str) -> str:
    return (
        f"The '{name}' feature is an optional extra and is off by default.\n"
        f"  Install deps:  {KNOWN_EXTRAS.get(name, 'pip install mahanai')}\n"
        f"  Then enable:   /extras enable {name}   (or MAHANAI_EXTRAS={name})"
    )
