# AutoCorrect

**System-wide, Android-like autocorrect and grammar correction for Windows.**
Runs locally/offline using a quantized LLM. Starts automatically at login, works across all applications.

![Python](https://img.shields.io/badge/python-3.10+-blue.svg)
![Platform](https://img.shields.io/badge/platform-Windows-lightgrey.svg)
![License](https://img.shields.io/badge/license-MIT-green.svg)

## Features

- 🎯 **Real-time autocorrect** — Corrects spelling when you finish a word with a space or punctuation
- 🧠 **Personal dictionary** — Learns your corrections locally, encrypted at rest (Fernet)
- 🖥️ **System-wide** — Works in any app not on the block list (VS Code and terminals are blocked by default — they ship their own)
- 🔒 **Fully offline** — No network calls, all processing local
- ⚡ **Low resource usage** — Runs on modest hardware (i5-10th gen, 16GB RAM); the pure-Python fallback needs no C++ compiler
- 🚀 **Auto-start** — Runs at Windows login via system tray
- 📝 **Grammar correction** — Offline LanguageTool integration (requires JRE, auto-downloaded)
- 🔮 **Next-word prediction** — Predicts next word based on context
- ✨ **Smart punctuation** — Auto-fixes spacing around punctuation
- 🔠 **Auto-capitalization** — Capitalizes sentences and proper nouns
- 🎮 **Suggestion popup** — Visual alternatives with auto-apply delay (configurable)
- 😀 **Emoji suggestions** — Context-aware emoji in popup

## Requirements

- Windows 10/11 (x64)
- Python 3.10+
- ~2.5 GB disk space for model
- 3-4 GB RAM recommended (2 GB minimum)

## Installation

```bash
pip install autocorrect-win
```

(The distribution is named `autocorrect-win` because `autocorrect` on PyPI belongs to an unrelated project.)

For local-LLM grammar correction instead of the symspell fallback:

```bash
pip install "autocorrect-win[llm]"
```

Or from source:

```bash
git clone https://github.com/Loafyy95/autocorrect
cd autocorrect
pip install -e .
```

### First Run

```bash
autocorrect-cli install
```

This downloads the model (~2 GB) and registers auto-start.

Then start the service:

```bash
autocorrect
```

A tray icon will appear. Right-click for options.

## Usage

### Automatic (Recommended)

Once installed and started, AutoCorrect runs in the background:
- Type normally in any application
- Corrections happen automatically when you finish a word with a space or punctuation

### CLI Commands

```bash
# Install (download model, register startup)
autocorrect-cli install

# Uninstall (remove startup, clean data)
autocorrect-cli uninstall

# Start service in background
autocorrect-cli start

# Stop service
autocorrect-cli stop

# Show status
autocorrect-cli status

# Configuration
autocorrect-cli config show
autocorrect-cli config get general.enabled
autocorrect-cli config set correction.spelling_enabled false

# Personal dictionary
autocorrect-cli dict stats
autocorrect-cli dict export my_dict.json
autocorrect-cli dict import my_dict.json
autocorrect-cli dict search "hello"

# Model management
autocorrect-cli model download
autocorrect-cli model info

# Test corrections
autocorrect-cli test spelling "teh"
autocorrect-cli test grammar "He go to school"
autocorrect-cli test predict "I want to"
```

## Configuration

Config file: `%USERPROFILE%\.local\share\autocorrect\config\config.toml`

```toml
[general]
enabled = true
start_on_boot = true
show_notifications = true
language = "auto"

[correction]
spelling_enabled = true
grammar_enabled = true
prediction_enabled = true
auto_capitalize = true
smart_punctuation = true
correction_delay_ms = 50
min_word_length = 2

[apps]
allow_list = []
block_list = ["cmd.exe", "powershell.exe", "Code.exe"]

[llm]
model_path = ""  # empty = default model location in the autocorrect data directory
n_ctx = 2048
n_threads = 6
n_batch = 512
temperature = 0.1

[privacy]
encrypt_dictionary = true
telemetry = false
max_buffer_chars = 500
```

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                      USER SESSION                            │
├─────────────────────────────────────────────────────────────┤
│  ┌────────────┐    ┌────────────┐    ┌──────────────────┐  │
│  │ Keyboard   │───▶│  IPC       │───▶│  LLM Service     │  │
│  │ Hook       │    │ (Named     │    │  (llama-cpp)     │  │
│  │ (WH_KEYB...)│    │  Pipe)    │    │  Qwen2.5-3B-Q4   │  │
│  └────────────┘    └────────────┘    └──────────────────┘  │
│       │                                    │                │
│       ▼                                    ▼                │
│  ┌──────────────────────────────────────────────────────┐  │
│  │              CORRECTION ENGINE                        │  │
│  │  • Per-app keystroke buffer                           │  │
│  │  • Word boundary detection                            │  │
│  │  • Context extraction (UI Automation)                 │  │
│  │  • Correction application                             │  │
│  │  • Next-word prediction cache                         │  │
│  └──────────────────────────────────────────────────────┘  │
│       │                                                    │
│       ▼                                                    │
│  ┌────────────┐  ┌────────────┐  ┌──────────────────┐    │
│  │ Personal   │  │  Config    │  │  System Tray     │    │
│  │ Dictionary │  │  (TOML)    │  │  (pystray)       │    │
│  │ (SQLite+Enc)│  │            │  │                  │    │
│  └────────────┘  └────────────┘  └──────────────────┘    │
└─────────────────────────────────────────────────────────────┘
```

### Components

| Component | Technology | Purpose |
|-----------|------------|---------|
| Keyboard Hook | `ctypes` (WH_KEYBOARD_LL) | Global keystroke interception |
| LLM Inference | `llama-cpp-python` (optional) | Local LLM (GGUF); falls back to symspell without the extra |
| Text Replacement | `ctypes` (SendInput) | Apply corrections in the focused control |
| IPC | `multiprocessing` queues | LLM child-process communication; fallback service runs in-process |
| Dictionary | SQLite + Fernet | Encrypted personal dictionary |
| Tray | `pystray` | System tray icon & menu |
| Startup | Registry + Task Scheduler | Auto-start at login |

## Model

Default: **Qwen2.5-3B-Instruct-Q4_K_M** (~2 GB)
- Quantized to 4-bit for CPU inference
- Runs at ~30-50 tokens/sec on i5-10th gen
- Good balance of quality/speed/size
- Requires the optional `llm` extra (`pip install "autocorrect-win[llm]"`); without it the service uses the symspell fallback automatically

Alternative models (place in `models/` directory):
- Phi-3.5-mini (3.8B) — slightly better quality
- Gemma-2-2B — smaller, faster
- SmolLM2-1.7B — minimal resources

## Privacy & Security

- **Offline operation** — Everything runs locally; the only network use is a one-time Java runtime download on first launch (skippable)
- **Encrypted dictionary** — The only data persisted is the personal dictionary, encrypted at rest (Fernet)
- **No telemetry** — No usage data collected
- **Memory-only buffers** — Typing buffers are never written to disk
- **Admin not required** — Runs with user privileges

## Troubleshooting

### Antivirus flags keyboard hook
Add exclusion for Python/autocorrect folder. The hook is required for system-wide operation.

### Corrections not working in specific app
- Add app to `allow_list` in config
- Some apps (games, admin-elevated) block hooks
- Corrections are skipped if focus changes or typing continues before they apply — finish the word and pause briefly

### High CPU/memory usage
- Reduce `n_threads` in config
- Use smaller model (Gemma-2-2B)
- Disable grammar/prediction if not needed

### Model download fails
```bash
# Manual download
autocorrect-cli model download
# Or download from Hugging Face directly
```

## Development

```bash
# Clone and install in dev mode
git clone https://github.com/Breddium/autocorrect
cd autocorrect
pip install -e ".[dev]"

# Run tests
pytest tests/ -v

# Lint
ruff check src/ tests/

# Type check
mypy src/
```

## Project Structure

```
autocorrect/
├── src/autocorrect/
│   ├── __init__.py         # Package exports
│   ├── __main__.py         # Entry point (python -m autocorrect)
│   ├── cli.py              # CLI commands
│   ├── config.py           # TOML configuration
│   ├── constants.py        # Constants & defaults
│   ├── engine.py           # Correction engine
│   ├── hook.py             # Keyboard hook (WH_KEYBOARD_LL)
│   ├── llm_service.py      # LLM inference service
│   ├── personal_dict.py    # Encrypted SQLite dictionary
│   ├── prompts.py          # LLM prompt templates
│   ├── settings_ui.py      # PyWebView settings interface
│   ├── startup.py          # Windows startup registration
│   ├── suggest_popup.py    # Correction suggestion popup
│   ├── tray.py             # System tray icon
│   └── utils.py            # Utilities
├── scripts/
│   └── download_model.py   # Model downloader
├── tests/
│   ├── test_config.py
│   ├── test_personal_dict.py
│   ├── test_prompts.py
│   ├── test_engine.py
│   ├── test_hook.py
│   ├── test_llm_service.py
│   ├── test_wordlist.py
│   └── integration/
│       └── test_correction_flow.py
└── assets/
    └── icon.ico            # Tray icon
```

## License

MIT License — see [LICENSE](LICENSE) for details.

## Acknowledgments

- [llama.cpp](https://github.com/ggerganov/llama.cpp) — Efficient LLM inference
- [Qwen](https://github.com/QwenLM/Qwen) — Base model
- [SymSpell](https://github.com/wolfgarbe/SymSpell) — Fast spelling correction
- Windows UI Automation — Text access APIs

---

**Made for Windows users who want Android-like typing experience everywhere.**
