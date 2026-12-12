"""Constants for the autocorrect package."""

from pathlib import Path

# Package info
PACKAGE_NAME = "autocorrect"
VERSION = "0.1.0"

# Paths
APP_DIR = Path.home() / ".local" / "share" / PACKAGE_NAME
MODEL_DIR = APP_DIR / "models"
CONFIG_DIR = APP_DIR / "config"
LOG_DIR = APP_DIR / "logs"

# Model
MODEL_FILENAME = "qwen2.5-3b-instruct-q4_k_m.gguf"
MODEL_URL = "https://huggingface.co/Qwen/Qwen2.5-3B-Instruct-GGUF/resolve/main/qwen2.5-3b-instruct-q4_k_m.gguf"
MODEL_SHA256 = "626b4a6678b86442240e33df819e00132d3ba7dddfe1cdc4fbb18e0a9615c62d"

# LLM Settings
LLM_N_CTX = 2048
LLM_N_THREADS = 6
LLM_N_BATCH = 512
LLM_N_GPU_LAYERS = 0  # CPU only for compatibility
LLM_TEMPERATURE = 0.1
LLM_TOP_P = 0.9
LLM_TOP_K = 40

# Named Pipe
PIPE_NAME = r"\\.\pipe\autocorrect_llm"
PIPE_BUFFER_SIZE = 65536

# Registry
REGISTRY_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
REGISTRY_VALUE_NAME = "AutoCorrect"

# Service identification
SERVICE_PID_FILE = APP_DIR / "service.pid"
SINGLE_INSTANCE_MUTEX = r"Local\AutoCorrect-Service"

# Keyboard Hook
WH_KEYBOARD_LL = 13
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105

# VK Codes
VK_SPACE = 0x20
VK_RETURN = 0x0D
VK_TAB = 0x09
VK_BACK = 0x08
VK_CONTROL = 0x11
VK_SHIFT = 0x10
VK_MENU = 0x12  # Alt
VK_OEM_PERIOD = 0xBE
VK_OEM_COMMA = 0xBC
VK_OEM_QUESTION = 0xBF
VK_OEM_1 = 0xBA  # ;:
VK_OEM_7 = 0xDE  # '"

# Word boundary characters ("'" excluded so contractions stay one word)
WORD_BOUNDARY_CHARS = {
    " ", "\t", "\n", "\r", ".", ",", "!", "?", ";", ":", '"', "(", ")", "[", "]", "{", "}"
}

# UI Automation
UIA_TIMEOUT_MS = 1000

# Personal Dictionary
DICT_DB_NAME = "personal_dict.db"
DICT_KEY_FILE = "dict_key.bin"
WORDLIST_FILE = APP_DIR / "wordlist.txt"

# Tray
TRAY_ICON_SIZE = (64, 64)

# Default Config
DEFAULT_CONFIG = {
    "general": {
        "enabled": True,
        "start_on_boot": True,
        "show_notifications": True,
        "language": "auto",
    },
    "correction": {
        "spelling_enabled": True,
        "grammar_enabled": True,
        "prediction_enabled": True,
        "auto_capitalize": True,
        "smart_punctuation": True,
        "correction_delay_ms": 50,
        "min_word_length": 2,
        "popup_enabled": True,
        "emoji_enabled": True,
        "popup_auto_apply_ms": 900,
        "learn_from_popup": False,
    },
    "apps": {
        "allow_list": [],
        "block_list": [
            "cmd.exe",
            "powershell.exe",
            "pwsh.exe",
            "wt.exe",
            "conhost.exe",
            "Code.exe",  # VS Code has its own
        ],
    },
    "llm": {
        "model_path": str(MODEL_DIR / MODEL_FILENAME),
        "n_ctx": LLM_N_CTX,
        "n_threads": LLM_N_THREADS,
        "n_batch": LLM_N_BATCH,
        "temperature": LLM_TEMPERATURE,
    },
    "privacy": {
        "encrypt_dictionary": True,
        "telemetry": False,
        "max_buffer_chars": 500,
    },
}

# Ensure directories exist
for dir_path in [APP_DIR, MODEL_DIR, CONFIG_DIR, LOG_DIR]:
    dir_path.mkdir(parents=True, exist_ok=True)