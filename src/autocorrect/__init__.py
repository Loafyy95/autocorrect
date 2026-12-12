"""
AutoCorrect - System-wide, Android-like autocorrect and grammar correction for Windows.
Runs locally/offline using a quantized LLM.
"""

__version__ = "0.1.0"
__author__ = "AutoCorrect Team"
__license__ = "MIT"

from .constants import (
    PACKAGE_NAME,
    VERSION,
    APP_DIR,
    MODEL_DIR,
    CONFIG_DIR,
    LOG_DIR,
    MODEL_FILENAME,
    MODEL_URL,
    DEFAULT_CONFIG,
)

from .config import (
    load_config,
    save_config,
    get_config,
    set_config,
    reset_config,
    validate_config,
    get_config_path,
)

from .personal_dict import (
    init_db,
    ensure_init,
    set_db_paths,
    add_word,
    add_correction,
    get_correction,
    is_known_word,
    get_top_words,
    get_top_corrections,
    search_words,
    delete_word,
    delete_correction,
    get_stats,
    export_dictionary,
    import_dictionary,
)

from .prompts import (
    build_spelling_prompt,
    build_grammar_prompt,
    build_prediction_prompt,
    parse_spelling_response,
    parse_grammar_response,
    parse_prediction_response,
    apply_smart_punctuation,
    apply_capitalization,
)

__all__ = [
    # Version info
    "__version__",
    "__author__",
    "__license__",
    # Constants
    "PACKAGE_NAME",
    "VERSION",
    "APP_DIR",
    "MODEL_DIR",
    "CONFIG_DIR",
    "LOG_DIR",
    "MODEL_FILENAME",
    "MODEL_URL",
    "DEFAULT_CONFIG",
    # Config
    "load_config",
    "save_config",
    "get_config",
    "set_config",
    "reset_config",
    "validate_config",
    "get_config_path",
    # Personal Dictionary
    "init_db",
    "ensure_init",
    "set_db_paths",
    "add_word",
    "add_correction",
    "get_correction",
    "is_known_word",
    "get_top_words",
    "get_top_corrections",
    "search_words",
    "delete_word",
    "delete_correction",
    "get_stats",
    "export_dictionary",
    "import_dictionary",
    # Prompts
    "build_spelling_prompt",
    "build_grammar_prompt",
    "build_prediction_prompt",
    "parse_spelling_response",
    "parse_grammar_response",
    "parse_prediction_response",
    "apply_smart_punctuation",
    "apply_capitalization",
]