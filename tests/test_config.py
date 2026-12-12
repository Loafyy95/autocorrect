"""Tests for config module."""

import copy
import tempfile
import os
from pathlib import Path

import pytest

# Set up test config directory
os.environ["HOME"] = tempfile.gettempdir()

from autocorrect.config import (
    load_config, save_config, get_config, set_config,
    reset_config, validate_config, get_config_path
)
from autocorrect.constants import DEFAULT_CONFIG


def test_load_config_defaults():
    """Test loading config returns defaults when no file exists."""
    config = load_config()
    assert config == DEFAULT_CONFIG


def test_save_and_load_config():
    """Test saving and loading config."""
    test_config = copy.deepcopy(DEFAULT_CONFIG)
    test_config["general"]["enabled"] = False
    test_config["correction"]["correction_delay_ms"] = 100

    assert save_config(test_config)
    loaded = load_config()
    assert loaded["general"]["enabled"] is False
    assert loaded["correction"]["correction_delay_ms"] == 100


def test_get_config():
    """Test getting config values by dot notation."""
    config = load_config()
    assert get_config("general.enabled") == config["general"]["enabled"]
    assert get_config("correction.min_word_length") == config["correction"]["min_word_length"]
    assert get_config("nonexistent.key", "default") == "default"


def test_set_config():
    """Test setting config values by dot notation."""
    assert set_config("general.enabled", False)
    assert get_config("general.enabled") is False

    assert set_config("correction.min_word_length", 3)
    assert get_config("correction.min_word_length") == 3


def test_reset_config():
    """Test resetting config to defaults."""
    set_config("general.enabled", False)
    assert get_config("general.enabled") is False

    assert reset_config()
    assert get_config("general.enabled") is True


def test_validate_config_valid():
    """Test validation of valid config."""
    # deepcopy: the shallow copy here used to mutate DEFAULT_CONFIG for later tests
    config = copy.deepcopy(DEFAULT_CONFIG)
    valid, errors = validate_config(config)
    assert valid
    assert errors == []


def test_validate_config_invalid():
    """Test validation catches invalid config."""
    config = copy.deepcopy(DEFAULT_CONFIG)
    config["general"]["enabled"] = "not_boolean"
    config["correction"]["min_word_length"] = -1

    valid, errors = validate_config(config)
    assert not valid
    assert len(errors) >= 2


def test_save_config_rejects_invalid():
    """Invalid config is refused instead of written to disk."""
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["apps"]["block_list"] = 5
    assert not save_config(bad)
    assert not get_config_path().exists()


def test_save_config_is_atomic():
    """No temporary file is left behind after saving."""
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    assert save_config(cfg)
    assert list(get_config_path().parent.glob("*.tmp")) == []


def test_load_sanitizes_invalid_values():
    """Invalid on-disk values fall back to defaults instead of crashing startup."""
    import tomli_w
    import autocorrect.config as config_module

    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["apps"]["block_list"] = 5
    path = get_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        tomli_w.dump(bad, f)

    config_module._config_cache = None  # force reload
    loaded = load_config()
    assert loaded["apps"]["block_list"] == DEFAULT_CONFIG["apps"]["block_list"]


def test_config_path():
    """Test getting config path."""
    path = get_config_path()
    assert path.name == "config.toml"
    # Path may be in temp directory during tests, just verify it's a valid path
    assert path.suffix == ".toml"