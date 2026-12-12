"""Pytest configuration and fixtures for autocorrect tests."""

import os
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest


@pytest.fixture(autouse=True)
def temp_config_dir():
    """Create a temporary config directory for each test to avoid pollution."""
    with tempfile.TemporaryDirectory() as tmpdir:
        tmpdir_path = Path(tmpdir)
        config_dir = tmpdir_path / "config"
        config_dir.mkdir(parents=True, exist_ok=True)

        # Patch the CONFIG_FILE and related paths in the config module
        with patch("autocorrect.config.CONFIG_FILE", config_dir / "config.toml"):
            with patch("autocorrect.config._config_cache", None):
                with patch("autocorrect.constants.CONFIG_DIR", config_dir):
                    with patch("autocorrect.constants.APP_DIR", tmpdir_path):
                        yield


@pytest.fixture(autouse=True)
def temp_dict_dir():
    """Create a temporary dictionary directory for each test."""
    with tempfile.TemporaryDirectory() as tmpdir:
        tmpdir_path = Path(tmpdir)
        db_path = tmpdir_path / "test_dict.db"
        key_path = tmpdir_path / "test_key.bin"

        # Patch the paths in personal_dict module
        with patch("autocorrect.personal_dict._DB_PATH", db_path):
            with patch("autocorrect.personal_dict._KEY_PATH", key_path):
                with patch("autocorrect.personal_dict._key_cache", None):
                    with patch("autocorrect.constants.APP_DIR", tmpdir_path):
                        from autocorrect.personal_dict import init_db
                        init_db()
                        yield


@pytest.fixture(autouse=True)
def reset_config_cache():
    """Reset config cache before each test."""
    import autocorrect.config as config_module
    config_module._config_cache = None
    yield
    config_module._config_cache = None