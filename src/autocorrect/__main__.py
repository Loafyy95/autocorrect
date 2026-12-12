"""Main entry point for autocorrect."""

import ctypes
import logging
import os
import sys
import threading
import time
from pathlib import Path

from .constants import (
    APP_DIR, MODEL_DIR, MODEL_FILENAME,
    SERVICE_PID_FILE, SINGLE_INSTANCE_MUTEX,
)
from .config import load_config, get_config
from .utils import setup_logging, get_logger, register_cleanup, run_cleanup
from .startup import register_startup, unregister_startup, is_registered_startup
from .tray import run_tray, set_engine as set_tray_engine
from .engine import CorrectionEngine
from .llm_service import get_global_service
from .personal_dict import ensure_init

logger = get_logger(__name__)

# Global instances
_llm_service: "LLMService | None" = None
_engine: "CorrectionEngine | None" = None
_tray_thread: "threading.Thread | None" = None
_shutdown_event = threading.Event()
_mutex_handle = None  # Held for the life of the process


def acquire_single_instance() -> bool:
    """Hold a named mutex so only one service instance runs per user session."""
    global _mutex_handle
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        kernel32.CreateMutexW.argtypes = [
            ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p
        ]
        _mutex_handle = kernel32.CreateMutexW(None, False, SINGLE_INSTANCE_MUTEX)
        return ctypes.get_last_error() != 183  # ERROR_ALREADY_EXISTS
    except Exception:
        return True  # never block startup because the guard itself failed


def _write_pid_file() -> None:
    try:
        SERVICE_PID_FILE.parent.mkdir(parents=True, exist_ok=True)
        SERVICE_PID_FILE.write_text(str(os.getpid()))
    except Exception as e:
        logger.warning(f"Could not write pid file: {e}")


def _remove_pid_file() -> None:
    try:
        if SERVICE_PID_FILE.exists() and SERVICE_PID_FILE.read_text().strip() == str(os.getpid()):
            SERVICE_PID_FILE.unlink()
    except Exception:
        pass


def check_model() -> bool:
    """Check if model exists, download if needed (only for the llama path)."""
    try:
        import llama_cpp  # noqa: F401
    except ImportError:
        logger.info("llama-cpp-python not installed — using built-in fallback, no model needed")
        return True

    config = load_config()
    configured = config.get("llm", {}).get("model_path", "")
    model_path = Path(configured) if configured else (MODEL_DIR / MODEL_FILENAME)
    if model_path.exists():
        return True

    logger.info("Model not found, downloading...")
    try:
        from .scripts.download_model import download_model
        return download_model()
    except Exception as e:
        logger.error(f"Failed to download model: {e}")
        return False


def start_services() -> bool:
    """Start LLM service and correction engine."""
    global _llm_service, _engine

    config = load_config()

    # Start LLM service (uses fallback if llama-cpp-python not available)
    logger.info("Starting LLM service...")
    _llm_service = get_global_service(config.get("llm", {}))
    if not _llm_service.start():
        logger.error("Failed to start LLM service")
        return False

    # Wait for model to load
    logger.info("Waiting for model to load...")
    if not _llm_service.wait_ready(timeout=60):
        logger.error("Model load timeout")
        return False

    logger.info("LLM service ready")

    # Initialize personal dictionary
    logger.info("Initializing personal dictionary...")
    ensure_init()

    # Start correction engine
    logger.info("Starting correction engine...")
    _engine = CorrectionEngine(_llm_service, config)
    if not _engine.start():
        logger.error("Failed to start correction engine")
        return False

    logger.info("Correction engine started")
    return True


def stop_services() -> None:
    """Stop all services."""
    global _llm_service, _engine

    logger.info("Stopping services...")
    _remove_pid_file()

    if _engine:
        _engine.stop()
        _engine = None

    if _llm_service:
        _llm_service.stop()
        _llm_service = None

    logger.info("Services stopped")


def main() -> int:
    """Main entry point."""
    # Setup logging
    setup_logging("autocorrect", logging.INFO)

    logger.info(f"Starting AutoCorrect v0.1.0")
    logger.info(f"App directory: {APP_DIR}")

    # Handle command line args
    if len(sys.argv) > 1:
        cmd = sys.argv[1]
        if cmd in ("-h", "--help"):
            return show_help()
        elif cmd == "install":
            return install()
        elif cmd == "uninstall":
            return uninstall()
        elif cmd == "config":
            return show_config()
        elif cmd == "dict":
            return manage_dict()
        elif cmd == "status":
            return show_status()
        elif cmd in ("start", "stop", "gui"):
            from .cli import main as cli_main
            return cli_main()
        else:
            # A typo like `autocorrect stop` must not launch the daemon
            print(f"Unknown command: {cmd}")
            print("Run 'autocorrect --help' for usage.")
            return 2

    if not acquire_single_instance():
        logger.error("AutoCorrect is already running")
        return 1

    # Check model
    if not check_model():
        logger.error("Model not available. Run 'autocorrect-cli install' to download.")
        return 1

    # Register startup if enabled
    if get_config("general.start_on_boot", True):
        register_startup()

    # Start services
    if not start_services():
        stop_services()
        return 1
    _write_pid_file()

    # Register cleanup
    register_cleanup(stop_services)

    # Run tray (blocks until exit)
    set_tray_engine(_engine)
    logger.info("Starting system tray...")
    run_tray(on_quit=lambda: _shutdown_event.set())

    # Wait for shutdown. run_tray only returns when the icon loop ended —
    # normally via on_quit, but also when the tray thread died. Set the event
    # either way so the process always cleans up instead of hanging.
    _shutdown_event.set()
    _shutdown_event.wait(timeout=0)

    # Cleanup
    run_cleanup()
    logger.info("AutoCorrect exited")
    return 0


def show_help() -> int:
    """Show help message."""
    print("AutoCorrect - System-wide autocorrect for Windows")
    print()
    print("Usage:")
    print("  autocorrect              Start AutoCorrect (runs in system tray)")
    print("  autocorrect --help       Show this help message")
    print("  autocorrect install      Download model and register startup")
    print("  autocorrect uninstall    Remove startup and clean up data")
    print("  autocorrect config       Show current configuration")
    print("  autocorrect dict stats   Show dictionary statistics")
    print("  autocorrect dict export  Export dictionary to JSON")
    print("  autocorrect status       Show service status")
    return 0


def install() -> int:
    """Install: download model, register startup."""
    logger.info("Installing AutoCorrect...")

    if not check_model():
        logger.error("Failed to download model")
        return 1

    register_startup()
    logger.info("AutoCorrect installed. Run 'autocorrect' to start.")
    return 0


def uninstall() -> int:
    """Uninstall: remove startup, clean up."""
    logger.info("Uninstalling AutoCorrect...")

    unregister_startup()

    # Optionally remove model and data
    import shutil
    if APP_DIR.exists():
        try:
            shutil.rmtree(APP_DIR)
            logger.info(f"Removed {APP_DIR}")
        except Exception as e:
            logger.warning(f"Could not remove app directory: {e}")

    logger.info("AutoCorrect uninstalled")
    return 0


def show_config() -> int:
    """Show current configuration."""
    from .config import load_config, get_config_path
    import json

    config = load_config()
    print(json.dumps(config, indent=2))
    print(f"\nConfig file: {get_config_path()}")
    return 0


def manage_dict() -> int:
    """Manage personal dictionary."""
    from .personal_dict import get_stats, export_dictionary
    from pathlib import Path

    if len(sys.argv) > 2:
        subcmd = sys.argv[2]
        if subcmd == "stats":
            stats = get_stats()
            print(f"Words: {stats['unique_words']}")
            print(f"Corrections: {stats['unique_corrections']}")
            print(f"Total word occurrences: {stats['total_word_occurrences']}")
            print(f"Total correction occurrences: {stats['total_correction_occurrences']}")
            return 0
        elif subcmd == "export":
            path = Path(sys.argv[3]) if len(sys.argv) > 3 else Path("autocorrect_dict.json")
            if export_dictionary(path):
                print(f"Exported to {path}")
                return 0
            return 1

    print("Usage: autocorrect dict [stats|export <path>]")
    return 1


def show_status() -> int:
    """Show service status."""
    from .startup import is_registered_startup
    from .utils import get_process_memory, format_bytes

    print(f"AutoCorrect v0.1.0")
    print(f"Startup registered: {is_registered_startup()}")
    print(f"Memory: {format_bytes(get_process_memory())}")
    print(f"Model: {MODEL_DIR / MODEL_FILENAME} ({'exists' if (MODEL_DIR / MODEL_FILENAME).exists() else 'missing'})")
    return 0


if __name__ == "__main__":
    sys.exit(main())