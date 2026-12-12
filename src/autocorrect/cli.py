"""CLI commands for autocorrect."""

import sys
from pathlib import Path

from .constants import APP_DIR, MODEL_DIR, MODEL_FILENAME, SERVICE_PID_FILE
from .config import load_config, save_config, get_config, set_config, reset_config, get_config_path, validate_config
from .personal_dict import get_stats, export_dictionary, import_dictionary, search_words, delete_word, delete_correction
from .scripts.download_model import download_model
from .startup import register_startup, unregister_startup, is_registered_startup
from .utils import get_logger, format_bytes, get_process_memory

logger = get_logger(__name__)


def _service_pid() -> int | None:
    """PID of the running service from the pid file, verified before use."""
    import os
    try:
        pid = int(SERVICE_PID_FILE.read_text().strip())
    except Exception:
        return None
    if pid == os.getpid():
        return None
    try:
        import psutil
        cmdline = " ".join(psutil.Process(pid).cmdline()).lower()
        if "autocorrect" not in cmdline:
            return None
        return pid
    except Exception:
        return None  # stale pid file or process gone


def main() -> int:
    """CLI entry point."""
    if len(sys.argv) < 2:
        print_usage()
        return 1

    cmd = sys.argv[1]

    if cmd in ("-h", "--help"):
        print_usage()
        return 0

    commands = {
        "install": cmd_install,
        "uninstall": cmd_uninstall,
        "start": cmd_start,
        "stop": cmd_stop,
        "status": cmd_status,
        "config": cmd_config,
        "dict": cmd_dict,
        "model": cmd_model,
        "test": cmd_test,
        "gui": cmd_gui,
    }

    if cmd not in commands:
        print(f"Unknown command: {cmd}")
        print_usage()
        return 1

    return commands[cmd](sys.argv[2:])


def print_usage() -> None:
    """Print usage information."""
    print("""
AutoCorrect CLI - System-wide autocorrect for Windows

Usage: autocorrect-cli <command> [args]

Commands:
  install           Download model and register startup
  uninstall         Remove startup and clean up data
  start             Start the autocorrect service (background)
  stop              Stop the autocorrect service
  status            Show service status
  config            Manage configuration
    config show                     Show current config
    config get <key>                Get config value
    config set <key> <value>        Set config value
    config reset                    Reset to defaults
  dict              Manage personal dictionary
    dict stats                      Show dictionary stats
    dict export [path]              Export dictionary to JSON
    dict import <path>              Import dictionary from JSON
    dict search <query>             Search words
    dict delete-word <word>         Delete a word
    dict delete-correction <word>   Delete a correction
  model             Manage model
    model download                  Download model
    model info                      Show model info
  test              Test correction
    test spelling <word>            Test spelling correction
    test grammar <sentence>         Test grammar correction
    test predict <context>          Test next-word prediction
  gui               Open the settings window
""")


# ─── Install/Uninstall ───
def cmd_install(args: list) -> int:
    """Install autocorrect extras (everything else comes with pip)."""
    logger.info("Installing AutoCorrect...")

    from .grammar import ensure_jre
    ensure_jre()  # ~45 MB one-time; grammar works without it but stays off

    try:
        import llama_cpp  # noqa: F401
        if not download_model():
            logger.warning("Model download failed; fallback service still works")
    except ImportError:
        logger.info("llama-cpp-python not installed — skipping the 2 GB model")

    register_startup()
    logger.info("AutoCorrect installed successfully")
    logger.info("Run 'autocorrect' to start the service")
    return 0


def cmd_uninstall(args: list) -> int:
    """Uninstall autocorrect."""
    logger.info("Uninstalling AutoCorrect...")

    # Stop the service first: deleting files under a running process hits
    # Windows file locks and leaves a half-deleted folder.
    if _service_pid() is not None:
        cmd_stop([])

    unregister_startup()

    # Remove app directory (retry: the model can take a moment to close)
    import shutil
    import time as _time
    if APP_DIR.exists():
        for attempt in range(3):
            try:
                shutil.rmtree(APP_DIR)
                logger.info(f"Removed {APP_DIR}")
                break
            except Exception as e:
                if attempt == 2:
                    logger.warning(f"Could not remove app directory: {e}")
                else:
                    _time.sleep(1)

    logger.info("AutoCorrect uninstalled")
    return 0


# ─── Service Control ───
def _pythonw() -> str:
    """pythonw.exe runs without a console window."""
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe")
    return str(pythonw if pythonw.exists() else exe)


def cmd_start(args: list) -> int:
    """Start service in background."""
    import subprocess
    import time as _time
    pid = _service_pid()
    if pid is not None:
        print(f"AutoCorrect is already running (PID: {pid})")
        return 0
    try:
        subprocess.Popen([_pythonw(), "-m", "autocorrect"],
                         creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as e:
        logger.error(f"Failed to start: {e}")
        return 1
    # Verify the detached child actually comes up (pid file appears)
    for _ in range(20):
        _time.sleep(0.5)
        pid = _service_pid()
        if pid is not None:
            logger.info(f"AutoCorrect started in background (PID: {pid})")
            return 0
    logger.error("AutoCorrect failed to start — check the logs")
    return 1


def cmd_gui(args: list) -> int:
    """Open the settings window."""
    import subprocess
    try:
        subprocess.Popen([_pythonw(), "-m", "autocorrect.settings_ui"],
                         creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return 0
    except Exception as e:
        print(f"Failed to open settings: {e}")
        return 1


def cmd_stop(args: list) -> int:
    """Stop service."""
    pid = _service_pid()
    if pid is None:
        print("No running AutoCorrect service found")
        return 1
    try:
        import psutil
        proc = psutil.Process(pid)
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except psutil.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2)
        SERVICE_PID_FILE.unlink(missing_ok=True)
        print(f"Stopped AutoCorrect (PID: {pid})")
        return 0
    except Exception as e:
        print(f"Failed to stop PID {pid}: {e}")
        return 1


# ─── Status ───
def cmd_status(args: list) -> int:
    """Show status."""
    from .startup import is_registered_startup

    model_path = MODEL_DIR / MODEL_FILENAME
    print(f"AutoCorrect v0.1.0")
    print(f"  Startup registered: {is_registered_startup()}")
    print(f"  Model: {model_path} ({'found' if model_path.exists() else 'MISSING'})")
    print(f"  App directory: {APP_DIR}")
    print(f"  Memory: {format_bytes(get_process_memory())}")

    pid = _service_pid()
    if pid is not None:
        print(f"  Service: RUNNING (PID: {pid})")
    else:
        print("  Service: STOPPED")

    return 0


# ─── Config ───
def cmd_config(args: list) -> int:
    """Manage configuration."""
    if not args:
        print("Usage: config show|get|set|reset")
        return 1

    subcmd = args[0]

    if subcmd == "show":
        import json
        config = load_config()
        print(json.dumps(config, indent=2))
        return 0

    elif subcmd == "get":
        if len(args) < 2:
            print("Usage: config get <key>")
            return 1
        value = get_config(args[1])
        print(value if value is not None else "NOT SET")
        return 0

    elif subcmd == "set":
        if len(args) < 3:
            print("Usage: config set <key> <value>")
            return 1
        # Try to parse value
        val = args[2]
        if val.lower() in ("true", "false"):
            val = val.lower() == "true"
        elif val.isdigit():
            val = int(val)
        else:
            try:
                val = float(val)
            except ValueError:
                pass
        if set_config(args[1], val):
            print(f"Set {args[1]} = {val}")
            return 0
        return 1

    elif subcmd == "reset":
        if reset_config():
            print("Configuration reset to defaults")
            return 0
        return 1

    elif subcmd == "validate":
        config = load_config()
        valid, errors = validate_config(config)
        if valid:
            print("Configuration is valid")
            return 0
        else:
            print("Configuration errors:")
            for e in errors:
                print(f"  - {e}")
            return 1

    elif subcmd == "path":
        print(get_config_path())
        return 0

    print("Usage: config show|get|set|reset|validate|path")
    return 1


# ─── Dictionary ───
def cmd_dict(args: list) -> int:
    """Manage personal dictionary."""
    if not args:
        print("Usage: dict stats|export|import|search|delete-word|delete-correction")
        return 1

    subcmd = args[0]

    if subcmd == "stats":
        stats = get_stats()
        print(f"Unique words: {stats['unique_words']}")
        print(f"Unique corrections: {stats['unique_corrections']}")
        print(f"Total word occurrences: {stats['total_word_occurrences']}")
        print(f"Total correction occurrences: {stats['total_correction_occurrences']}")
        return 0

    elif subcmd == "export":
        path = Path(args[1]) if len(args) > 1 else Path("autocorrect_dict.json")
        if export_dictionary(path):
            print(f"Exported to {path}")
            return 0
        return 1

    elif subcmd == "import":
        if len(args) < 2:
            print("Usage: dict import <path>")
            return 1
        words, corrections = import_dictionary(Path(args[1]))
        print(f"Imported {words} words, {corrections} corrections")
        return 0

    elif subcmd == "search":
        if len(args) < 2:
            print("Usage: dict search <query>")
            return 1
        results = search_words(args[1])
        for r in results:
            print(f"  {r['word']} (count: {r['count']}, lang: {r['lang']})")
        return 0

    elif subcmd == "delete-word":
        if len(args) < 2:
            print("Usage: dict delete-word <word>")
            return 1
        if delete_word(args[1]):
            print(f"Deleted word: {args[1]}")
            return 0
        print(f"Word not found: {args[1]}")
        return 1

    elif subcmd == "delete-correction":
        if len(args) < 2:
            print("Usage: dict delete-correction <bad_word>")
            return 1
        if delete_correction(args[1]):
            print(f"Deleted correction: {args[1]}")
            return 0
        print(f"Correction not found: {args[1]}")
        return 1

    print("Usage: dict stats|export|import|search|delete-word|delete-correction")
    return 1


# ─── Model ───
def cmd_model(args: list) -> int:
    """Manage model."""
    if not args:
        print("Usage: model download|info")
        return 1

    subcmd = args[0]

    if subcmd == "download":
        if download_model():
            print("Model downloaded successfully")
            return 0
        return 1

    elif subcmd == "info":
        model_path = MODEL_DIR / MODEL_FILENAME
        print(f"Model: {MODEL_FILENAME}")
        print(f"Path: {model_path}")
        print(f"Exists: {model_path.exists()}")
        if model_path.exists():
            size = model_path.stat().st_size
            print(f"Size: {format_bytes(size)}")
        return 0

    print("Usage: model download|info")
    return 1


# ─── Test ───
def cmd_test(args: list) -> int:
    """Test correction functions."""
    if not args:
        print("Usage: test spelling|grammar|predict <text>")
        return 1

    subcmd = args[0]
    text = " ".join(args[1:]) if len(args) > 1 else ""

    from .llm_service import get_global_service
    from .config import load_config

    config = load_config()
    llm = get_global_service(config.get("llm", {}))
    if not llm.start() or not llm.wait_ready(30):
        print("Failed to start LLM")
        return 1

    try:
        if subcmd == "spelling":
            if not text:
                print("Usage: test spelling <word>")
                return 1
            from .prompts import build_spelling_prompt, parse_spelling_response
            prompt = build_spelling_prompt(text)
            response = llm.complete(prompt, max_tokens=20)
            result = parse_spelling_response(response)
            print(f"Input:    {text}")
            print(f"Corrected: {result}")
            return 0

        elif subcmd == "grammar":
            if not text:
                print("Usage: test grammar <sentence>")
                return 1
            from .prompts import build_grammar_prompt, parse_grammar_response
            prompt = build_grammar_prompt(text)
            response = llm.complete(prompt, max_tokens=100)
            result = parse_grammar_response(response)
            print(f"Input:     {text}")
            print(f"Corrected: {result}")
            return 0

        elif subcmd == "predict":
            from .prompts import build_prediction_prompt, parse_prediction_response
            prompt = build_prediction_prompt(text)
            response = llm.complete(prompt, max_tokens=50)
            result = parse_prediction_response(response)
            print(f"Context: {text}")
            print(f"Predictions: {result}")
            return 0

        print("Usage: test spelling|grammar|predict <text>")
        return 1
    finally:
        llm.stop()


if __name__ == "__main__":
    sys.exit(main())