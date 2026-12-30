from __future__ import annotations

try:
    import tomllib
except ImportError:  # Python 3.10
    import tomli as tomllib
import unittest
from pathlib import Path

import mahanai


class ReleaseIdentityTests(unittest.TestCase):
    def test_runtime_and_package_versions_match(self) -> None:
        pyproject_path = Path(__file__).parents[1] / "pyproject.toml"
        with pyproject_path.open("rb") as handle:
            package_version = tomllib.load(handle)["project"]["version"]

        self.assertEqual(package_version, mahanai.__version__)

    def test_changelog_has_current_version_section(self) -> None:
        changelog = (Path(__file__).parents[1] / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn(f"## [{mahanai.__version__}]", changelog)


if __name__ == "__main__":
    unittest.main()
