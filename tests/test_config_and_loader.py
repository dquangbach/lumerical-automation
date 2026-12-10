"""Unit tests for configuration parsing and Lumerical installation resolution."""

from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from eda_automation.core.config import LumericalBackend, load_settings, parse_dotenv_file
from eda_automation.core.exceptions import (
    ConfigurationError,
    LumericalInstallationNotFoundError,
)
from eda_automation.solvers.lumerical.loader import (
    resolve_lumerical_home,
    validate_lumerical_installation,
)


class ConfigAndLoaderTests(unittest.TestCase):
    """Verify configuration loading, .env parsing, and path validation."""

    def test_parse_dotenv_preserves_windows_backslashes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            env_file = Path(tmp_dir) / ".env"
            env_file.write_text(
                'LUMERICAL_HOME="D:\\Program Files\\Lumerical\\v241"\n'
                "LUMERICAL_BACKEND=pylumerical # inline comment\n"
                "LUMERICAL_HIDE_GUI=true\n",
                encoding="utf-8",
            )
            parsed = parse_dotenv_file(env_file)
            self.assertEqual(parsed["LUMERICAL_HOME"], r"D:\Program Files\Lumerical\v241")
            self.assertEqual(parsed["LUMERICAL_BACKEND"], "pylumerical")
            self.assertEqual(parsed["LUMERICAL_HIDE_GUI"], "true")

    def test_env_var_overrides_dotenv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            env_file = Path(tmp_dir) / ".env"
            env_file.write_text(
                "LUMERICAL_BACKEND=native\nLUMERICAL_HIDE_GUI=false\n",
                encoding="utf-8",
            )
            with patch.dict(
                os.environ,
                {"LUMERICAL_BACKEND": "auto", "LUMERICAL_HIDE_GUI": "true"},
                clear=False,
            ):
                settings = load_settings(dotenv_path=env_file)
                self.assertEqual(settings.lumerical_backend, LumericalBackend.AUTO)
                self.assertTrue(settings.hide_gui)
                self.assertFalse(settings.gui_visible)

    def test_invalid_backend_raises_configuration_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            env_file = Path(tmp_dir) / ".env"
            env_file.write_text("LUMERICAL_BACKEND=invalid_backend\n", encoding="utf-8")
            with patch.dict(os.environ, {}, clear=True):
                with self.assertRaises(ConfigurationError):
                    load_settings(dotenv_path=env_file)

    def test_resolve_parent_directory_finds_latest_version_subdir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            parent = Path(tmp_dir)
            for tag in ("v232", "v241"):
                (parent / tag / "bin").mkdir(parents=True)
                (parent / tag / "api" / "python").mkdir(parents=True)

            resolved = resolve_lumerical_home(parent)
            self.assertEqual(resolved, (parent / "v241").resolve())

    def test_validate_installation_reports_missing_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir) / "v241"
            (root / "bin").mkdir(parents=True)
            (root / "api" / "python").mkdir(parents=True)

            with self.assertRaises(LumericalInstallationNotFoundError):
                validate_lumerical_installation(root)


if __name__ == "__main__":
    unittest.main()
