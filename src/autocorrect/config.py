"""Configuration management for autocorrect."""

import copy
import os
import sys
import threading
from pathlib import Path
from typing import Any, Dict, Optional

# Use tomllib (stdlib) for Python 3.11+, tomli for older
if sys.version_info >= (3, 11):
    import tomllib as tomli
else:
    import tomli

import tomli_w

from .constants import CONFIG_DIR, DEFAULT_CONFIG

CONFIG_FILE = CONFIG_DIR / "config.toml"

_config_cache: Optional[Dict[str, Any]] = None
_config_mtime: Optional[float] = None
_config_lock = threading.Lock()


def load_config() -> Dict[str, Any]:
    """Load configuration from TOML file, merging with defaults."""
    global _config_cache, _config_mtime
    with _config_lock:
        try:
            mtime = CONFIG_FILE.stat().st_mtime if CONFIG_FILE.exists() else None
        except OSError:
            mtime = None

        # Reload when the file changed on disk (hand edits, `config set` elsewhere)
        if _config_cache is not None and mtime == _config_mtime:
            return _config_cache

        config = copy.deepcopy(DEFAULT_CONFIG)

        if mtime is not None:
            try:
                with open(CONFIG_FILE, "rb") as f:
                    user_config = tomli.load(f)
                config = _deep_merge(config, user_config)
            except Exception as e:
                print(f"Warning: Failed to load config: {e}", file=sys.stderr)

        config = _sanitize_config(config)
        _config_cache = config
        _config_mtime = mtime
        return config


def save_config(config: Dict[str, Any]) -> bool:
    """Validate and atomically save configuration to TOML."""
    global _config_cache, _config_mtime
    valid, errors = validate_config(config)
    if not valid:
        print(f"Refusing to save invalid config: {errors}", file=sys.stderr)
        return False

    with _config_lock:
        try:
            CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
            # Temp file + fsync + replace: a crash can never leave a torn config
            tmp_file = CONFIG_FILE.with_name(CONFIG_FILE.name + ".tmp")
            with open(tmp_file, "wb") as f:
                tomli_w.dump(config, f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_file, CONFIG_FILE)
            _config_cache = config
            _config_mtime = CONFIG_FILE.stat().st_mtime
            return True
        except Exception as e:
            print(f"Error saving config: {e}", file=sys.stderr)
            return False


def _sanitize_config(config: Dict[str, Any]) -> Dict[str, Any]:
    """Replace invalid values with defaults so one bad key cannot crash startup."""
    defaults = DEFAULT_CONFIG
    for section in ("general", "correction", "apps", "llm", "privacy"):
        if not isinstance(config.get(section), dict):
            config[section] = copy.deepcopy(defaults[section])

    def fix(section: str, key: str, ok) -> None:
        if not ok(config[section].get(key)):
            config[section][key] = copy.deepcopy(defaults[section][key])

    fix("general", "enabled", lambda v: isinstance(v, bool))
    fix("general", "start_on_boot", lambda v: isinstance(v, bool))
    fix("general", "show_notifications", lambda v: isinstance(v, bool))
    fix("general", "language", lambda v: isinstance(v, str))
    for key in ("spelling_enabled", "grammar_enabled", "prediction_enabled",
                "auto_capitalize", "smart_punctuation", "popup_enabled",
                "emoji_enabled", "learn_from_popup"):
        fix("correction", key, lambda v: isinstance(v, bool))
    fix("correction", "correction_delay_ms", lambda v: isinstance(v, int) and v >= 0)
    fix("correction", "popup_auto_apply_ms",
        lambda v: isinstance(v, int) and (v == 0 or 300 <= v <= 5000))
    fix("correction", "min_word_length", lambda v: isinstance(v, int) and v >= 1)
    fix("apps", "allow_list", lambda v: isinstance(v, list))
    fix("apps", "block_list", lambda v: isinstance(v, list))
    for key in ("allow_list", "block_list"):
        # Non-string entries would crash the hook's .lower() — drop them
        config["apps"][key] = [
            x for x in config["apps"][key] if isinstance(x, str)
        ][:200]
    fix("llm", "n_ctx", lambda v: isinstance(v, int) and v >= 512)
    fix("llm", "n_threads", lambda v: isinstance(v, int) and v >= 1)
    fix("llm", "n_batch", lambda v: isinstance(v, int) and v >= 1)
    fix("llm", "temperature", lambda v: isinstance(v, (int, float)) and 0 <= v <= 2)
    fix("llm", "model_path", lambda v: isinstance(v, str) and bool(v))
    fix("privacy", "encrypt_dictionary", lambda v: isinstance(v, bool))
    fix("privacy", "telemetry", lambda v: isinstance(v, bool))
    fix("privacy", "max_buffer_chars", lambda v: isinstance(v, int) and v >= 100)
    return config


def get_config(key: str, default: Any = None) -> Any:
    """Get a config value by dot-notation key (e.g., 'general.enabled')."""
    config = load_config()
    keys = key.split(".")
    value = config
    for k in keys:
        if isinstance(value, dict):
            value = value.get(k)
        else:
            return default
        if value is None:
            return default
    return value


def set_config(key: str, value: Any) -> bool:
    """Set a config value by dot-notation key."""
    config = copy.deepcopy(load_config())
    keys = key.split(".")
    target = config
    for k in keys[:-1]:
        if k not in target or not isinstance(target[k], dict):
            target[k] = {}
        target = target[k]
    target[keys[-1]] = value
    return save_config(config)


def reset_config() -> bool:
    """Reset configuration to defaults."""
    global _config_cache, _config_mtime
    with _config_lock:
        try:
            if CONFIG_FILE.exists():
                CONFIG_FILE.unlink()
            _config_cache = None  # Force reload on next access
            _config_mtime = None
            return True
        except Exception as e:
            print(f"Error resetting config: {e}", file=sys.stderr)
            return False


def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    """Deep merge two dictionaries."""
    result = base.copy()
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def validate_config(config: Dict[str, Any]) -> tuple[bool, list[str]]:
    """Validate configuration structure and values."""
    errors = []

    # Check required sections
    required_sections = ["general", "correction", "apps", "llm", "privacy"]
    for section in required_sections:
        if section not in config:
            errors.append(f"Missing required section: {section}")
        elif not isinstance(config[section], dict):
            errors.append(f"Section {section} must be a table")

    # Validate types
    if isinstance(config.get("general"), dict):
        g = config["general"]
        if not isinstance(g.get("enabled"), bool):
            errors.append("general.enabled must be boolean")
        if not isinstance(g.get("start_on_boot"), bool):
            errors.append("general.start_on_boot must be boolean")

    if isinstance(config.get("correction"), dict):
        c = config["correction"]
        for key in ["spelling_enabled", "grammar_enabled", "prediction_enabled",
                    "auto_capitalize", "smart_punctuation", "popup_enabled",
                    "emoji_enabled", "learn_from_popup"]:
            if not isinstance(c.get(key), bool):
                errors.append(f"correction.{key} must be boolean")
        if not isinstance(c.get("correction_delay_ms"), int) or c.get("correction_delay_ms", 0) < 0:
            errors.append("correction.correction_delay_ms must be non-negative integer")
        if not isinstance(c.get("min_word_length"), int) or c.get("min_word_length", 0) < 1:
            errors.append("correction.min_word_length must be positive integer")

    if isinstance(config.get("apps"), dict):
        a = config["apps"]
        for key in ["allow_list", "block_list"]:
            if not isinstance(a.get(key), list):
                errors.append(f"apps.{key} must be list")

    if isinstance(config.get("llm"), dict):
        l = config["llm"]
        if not isinstance(l.get("n_ctx"), int) or l.get("n_ctx", 0) < 512:
            errors.append("llm.n_ctx must be >= 512")
        if not isinstance(l.get("n_threads"), int) or l.get("n_threads", 0) < 1:
            errors.append("llm.n_threads must be >= 1")
        if not isinstance(l.get("temperature"), (int, float)) or not 0 <= l.get("temperature", 0) <= 2:
            errors.append("llm.temperature must be between 0 and 2")

    if isinstance(config.get("privacy"), dict):
        p = config["privacy"]
        if not isinstance(p.get("encrypt_dictionary"), bool):
            errors.append("privacy.encrypt_dictionary must be boolean")
        if not isinstance(p.get("telemetry"), bool):
            errors.append("privacy.telemetry must be boolean")
        if not isinstance(p.get("max_buffer_chars"), int) or p.get("max_buffer_chars", 0) < 100:
            errors.append("privacy.max_buffer_chars must be >= 100")

    return len(errors) == 0, errors


def get_config_path() -> Path:
    """Get the path to the config file."""
    return CONFIG_FILE