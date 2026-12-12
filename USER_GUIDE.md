# AutoCorrect — Complete User Guide

## Overview

AutoCorrect is a system-wide, Android-like autocorrect and grammar correction tool for Windows. It runs locally/offline, starts automatically at login, and works across all applications.

## Quick Start (Easiest Way)

### Option 1: Install from PyPI (Recommended)

```bash
# Install the base package (symspell fallback for spelling)
pip install autocorrect-win

# Or with LLM grammar correction (requires ~2.5 GB model download)
pip install "autocorrect-win[llm]"
```

### Option 2: Install from Source

```bash
git clone https://github.com/Breddium/autocorrect
cd autocorrect
pip install -e .
```

---

## First-Time Setup

### 1. Install and Download Model

```bash
# Download model (~2 GB) and register auto-start
autocorrect-cli install
```

This command:
- Downloads the Qwen2.5-3B quantized model
- Registers AutoCorrect to start at Windows login
- Creates necessary config directories

### 2. Start the Service

```bash
# Start the background service
autocorrect
```

A tray icon will appear in your system tray. Right-click it for options.

### 3. Open Settings (Optional)

```bash
# Open the graphical settings window
autocorrect-cli config gui
```

Or right-click the tray icon → **Settings**

---

## Configuration

### Configuration File Location

```
%USERPROFILE%\.local\share\autocorrect\config\config.toml
```

### Key Settings

#### General
| Setting | Default | Description |
|---------|---------|-------------|
| `enabled` | `true` | Master switch for all corrections |
| `start_on_boot` | `true` | Auto-start at Windows login |
| `show_notifications` | `true` | Show tray notifications |
| `language` | `"auto"` | Language detection |

#### Correction Behavior
| Setting | Default | Description |
|---------|---------|-------------|
| `spelling_enabled` | `true` | Enable spelling correction |
| `grammar_enabled` | `true` | Enable grammar correction (LanguageTool) |
| `prediction_enabled` | `true` | Enable next-word prediction |
| `auto_capitalize` | `true` | Auto-capitalize sentences |
| `smart_punctuation` | `true` | Fix punctuation spacing |
| `correction_delay_ms` | `50` | Minimum gap between corrections |
| `min_word_length` | `2` | Minimum word length to correct |
| `popup_enabled` | `true` | Show suggestion popup |
| `emoji_enabled` | `true` | Show emoji suggestions |
| `popup_auto_apply_ms` | `900` | Auto-apply first suggestion after ms (0 = off) |
| `learn_from_popup` | `false` | **NEW**: Save popup selections as learned corrections |

#### Apps Block List
```toml
[apps]
block_list = ["cmd.exe", "powershell.exe", "pwsh.exe", "wt.exe", "conhost.exe", "Code.exe"]
```
Add apps where AutoCorrect should stay out (e.g., games, terminals, code editors).

#### Privacy
| Setting | Default | Description |
|---------|---------|-------------|
| `encrypt_dictionary` | `true` | Encrypt personal dictionary at rest |
| `telemetry` | `false` | No telemetry collected |
| `max_buffer_chars` | `500` | Max keystroke buffer per app |

---

## The "Learn from Popup" Setting (NEW)

**Default: OFF** — This is the key feature you requested!

### How It Works

| Setting | Behavior |
|---------|----------|
| `learn_from_popup = false` (default) | Popup appears **every time** for misspelled words. Selecting a suggestion applies it once but does **not** save it permanently. Next time you type the same typo, the popup appears again. |
| `learn_from_popup = true` | Selecting a suggestion saves it as a learned correction. The popup won't appear again for that word (old behavior). |

### Why This Matters

- **Default (OFF)**: You stay in control. The popup is a *suggestion tool*, not a permanent learning mechanism. Great for catching typos without polluting your dictionary.
- **ON**: Behaves like traditional autocorrect — one selection "teaches" it forever.

### To Enable Learning

1. Open Settings: `autocorrect-cli config gui`
2. Go to **General** → **Suggestions**
3. Toggle **"Learn from popup"** ON
4. Click **Save changes**

Or via CLI:
```bash
autocorrect-cli config set correction.learn_from_popup true
```

---

## Daily Usage

### Automatic Corrections

Just type normally in any application:
- Corrections trigger when you finish a word with **space** or **punctuation** (`. , ! ? ; :`)
- The popup appears near your cursor with up to 3 alternatives
- **Hover** the popup to pause auto-apply timer
- **Click** a suggestion to apply it
- **Continue typing** to dismiss

### Keyboard Shortcuts

| Action | Key |
|--------|-----|
| Open Settings | Right-click tray → Settings |
| Show/Hide Popup | Automatic (on word boundary) |
| Pause Auto-Apply | Hover mouse over popup |

### CLI Commands

```bash
# Service management
autocorrect-cli start      # Start background service
autocorrect-cli stop       # Stop service
autocorrect-cli status     # Check service status
autocorrect-cli restart    # Restart service

# Configuration
autocorrect-cli config show              # Show all config
autocorrect-cli config get <key>         # Get specific value
autocorrect-cli config set <key> <value> # Set value
autocorrect-cli config gui               # Open graphical settings

# Personal Dictionary
autocorrect-cli dict stats       # Show dictionary statistics
autocorrect-cli dict export file.json  # Export to JSON
autocorrect-cli dict import file.json  # Import from JSON
autocorrect-cli dict search "term"     # Search words/corrections

# Model Management
autocorrect-cli model download   # Download/update model
autocorrect-cli model info       # Show model info

# Testing
autocorrect-cli test spelling "teh"
autocorrect-cli test grammar "He go to school"
autocorrect-cli test predict "I want to"
```

---

## How It Works (Architecture)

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
│  │  • Correction application (SendInput)                 │  │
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
| LLM Inference | `llama-cpp-python` (optional) | Local LLM (GGUF); falls back to SymSpell |
| Text Replacement | `ctypes` (SendInput) | Apply corrections in focused control |
| IPC | `multiprocessing` queues | LLM child-process communication |
| Dictionary | SQLite + Fernet | Encrypted personal dictionary |
| Settings UI | `pywebview` (HTML/CSS/JS) | Native settings window |
| Popup | `tkinter` | Suggestion card near cursor |
| Tray | `pystray` | System tray icon & menu |
| Startup | Registry + Task Scheduler | Auto-start at login |

---

## Privacy & Security

- **Fully offline** — Everything runs locally; only network use is one-time JRE download (skippable)
- **Encrypted dictionary** — Personal dictionary encrypted at rest (Fernet/AES-256)
- **No telemetry** — Zero usage data collected
- **Memory-only buffers** — Typing buffers never written to disk
- **No admin required** — Runs with standard user privileges
- **Open source** — MIT License, audit the code yourself

---

## Troubleshooting

### Antivirus Flags Keyboard Hook
Add exclusion for Python/autocorrect folder. The low-level hook is required for system-wide operation.

### Corrections Not Working in Specific App
- Add app to `allow_list` in config
- Some apps (games, admin-elevated) block hooks
- Finish the word and pause briefly — corrections skip if focus changes or typing continues

### High CPU/Memory Usage
- Reduce `n_threads` in `[llm]` config section
- Use smaller model (Gemma-2-2B, SmolLM2-1.7B)
- Disable grammar/prediction if not needed: `grammar_enabled = false`

### Model Download Fails
```bash
# Manual download
autocorrect-cli model download
# Or download from Hugging Face directly:
# https://huggingface.co/Qwen/Qwen2.5-3B-Instruct-GGUF/resolve/main/qwen2.5-3b-instruct-q4_k_m.gguf
```

### Popup Not Showing
1. Check `popup_enabled = true` in config
2. Ensure app isn't in `block_list`
3. Verify `popup_auto_apply_ms` isn't 0 (instant apply hides popup)
4. Try `learn_from_popup = false` (default) — learned corrections bypass popup

### Windows Built-in Autocorrect Interference
Windows has its own autocorrect (Settings → Devices → Typing). Disable it if you see double corrections.

---

## Advanced: Custom Models

Place any GGUF model in the models directory:
```
%USERPROFILE%\.local\share\autocorrect\models\
```

Then update config:
```toml
[llm]
model_path = "C:\\Users\\You\\.local\\share\\autocorrect\\models\\your-model.gguf"
```

Recommended alternatives:
- **Phi-3.5-mini (3.8B)** — Better quality
- **Gemma-2-2B** — Smaller, faster
- **SmolLM2-1.7B** — Minimal resources

---

## Uninstall

```bash
# Stop service and remove startup registration
autocorrect-cli uninstall

# Remove package
pip uninstall autocorrect-win
```

This removes:
- Startup registration
- Config files (optional: keep personal dictionary)
- Model files (optional)

---

## Development

### Setup Development Environment

```bash
git clone https://github.com/Breddium/autocorrect
cd autocorrect
pip install -e ".[dev]"
```

### Run Tests

```bash
# All tests
pytest tests/ -v

# Specific test file
pytest tests/integration/test_correction_flow.py -v

# With coverage
pytest tests/ --cov=autocorrect
```

### Code Quality

```bash
# Lint
ruff check src/ tests/

# Format
ruff format src/ tests/

# Type check
mypy src/
```

### Build Package

```bash
pip install hatch
hatch build
# Output in dist/
```

---

## System Requirements

| Requirement | Minimum | Recommended |
|-------------|---------|-------------|
| OS | Windows 10 (x64) | Windows 11 |
| Python | 3.10+ | 3.11+ |
| RAM | 2 GB | 4 GB+ |
| Disk | 2.5 GB | 3 GB+ |
| CPU | Any x64 | i5-10th gen / Ryzen 5+ |

---

## License

MIT License — see [LICENSE](LICENSE) for details.

---

## Support & Contributing

- **Issues**: https://github.com/Breddium/autocorrect/issues
- **Discussions**: https://github.com/Breddium/autocorrect/discussions
- **PRs welcome**: Fork, branch, commit, push, PR

---

## Changelog Highlights

### v0.1.0 (Current)
- System-wide autocorrect with SymSpell fallback
- Optional LLM grammar correction (LanguageTool)
- Personal dictionary with Fernet encryption
- Suggestion popup with configurable auto-apply
- **NEW**: `learn_from_popup` config (default OFF — popup every time)
- Next-word prediction
- Smart punctuation & auto-capitalization
- Emoji suggestions
- System tray with settings UI
- Auto-start at login
- Full test suite (79 tests passing)

---

*Made for Windows users who want Android-like typing experience everywhere.*