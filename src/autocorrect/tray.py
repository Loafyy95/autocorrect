"""System tray icon and menu for autocorrect."""

import threading
from pathlib import Path
from typing import Callable, Optional

import pystray
from PIL import Image, ImageDraw, ImageFont

from .config import load_config, save_config, get_config, set_config
from .constants import APP_DIR, TRAY_ICON_SIZE
from .utils import get_logger, register_cleanup

logger = get_logger(__name__)

# Global state
_tray_icon: Optional[pystray.Icon] = None
_tray_thread: Optional[threading.Thread] = None
_on_quit_callback: Optional[Callable[[], None]] = None
_engine = None  # Will be set by main


def create_icon(enabled: bool = True) -> Image.Image:
    """Create tray icon image."""
    size = TRAY_ICON_SIZE
    img = Image.new('RGBA', size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Background circle
    margin = 4
    bbox = [margin, margin, size[0] - margin, size[1] - margin]

    if enabled:
        # Green checkmark background
        draw.ellipse(bbox, fill=(40, 167, 69, 255), outline=(25, 135, 84, 255), width=2)
        # White checkmark
        check_points = [
            (size[0] * 0.25, size[1] * 0.5),
            (size[0] * 0.45, size[1] * 0.7),
            (size[0] * 0.75, size[1] * 0.3),
        ]
        draw.line([check_points[0], check_points[1]], fill=(255, 255, 255, 255), width=3)
        draw.line([check_points[1], check_points[2]], fill=(255, 255, 255, 255), width=3)
    else:
        # Red X background
        draw.ellipse(bbox, fill=(220, 53, 69, 255), outline=(200, 35, 51, 255), width=2)
        # White X
        cross_margin = size[0] * 0.3
        draw.line(
            [(cross_margin, cross_margin), (size[0] - cross_margin, size[1] - cross_margin)],
            fill=(255, 255, 255, 255), width=3
        )
        draw.line(
            [(size[0] - cross_margin, cross_margin), (cross_margin, size[1] - cross_margin)],
            fill=(255, 255, 255, 255), width=3
        )

    return img


def build_menu(icon: pystray.Icon) -> pystray.Menu:
    """Build the tray menu."""
    config = load_config()
    enabled = config.get("general", {}).get("enabled", True)

    def toggle_enabled(icon, item):
        new_state = not get_config("general.enabled", True)
        set_config("general.enabled", new_state)
        update_icon_state(new_state)
        if _engine:
            _engine.update_config(load_config())
        # Menu will reflect new state on next open (checked=lambda reads config)

    def open_config(icon, item):
        import subprocess
        import sys
        from .config import get_config_path
        if sys.platform == "win32":
            # Popen, not run: Notepad must not block the tray message loop
            subprocess.Popen(["notepad.exe", str(get_config_path())])

    def open_settings(icon, item):
        launch_settings()

    def show_stats(icon, item):
        from .personal_dict import get_stats
        stats = get_stats()
        eng_stats = _engine.get_stats() if _engine else {}

        msg = (
            f"AutoCorrect Statistics\n\n"
            f"Words learned: {stats['unique_words']}\n"
            f"Corrections learned: {stats['unique_corrections']}\n"
            f"Total corrections: {eng_stats.get('spelling_corrections', 0) + eng_stats.get('grammar_corrections', 0)}\n"
            f"Spelling fixes: {eng_stats.get('spelling_corrections', 0)}\n"
            f"Grammar fixes: {eng_stats.get('grammar_corrections', 0)}\n"
            f"Predictions shown: {eng_stats.get('predictions_shown', 0)}\n"
            f"Uptime: {eng_stats.get('uptime', 0)/3600:.1f} hours"
        )
        icon.notify(msg, "AutoCorrect Statistics")

    def manage_dictionary(icon, item):
        import subprocess
        import sys
        if sys.platform == "win32":
            subprocess.run(["cmd", "/c", "start", "", str(APP_DIR)])

    def quit_app(icon, item):
        logger.info("Quit requested from tray")
        icon.stop()
        if _on_quit_callback:
            _on_quit_callback()

    return pystray.Menu(
        pystray.MenuItem(
            "Enabled",
            toggle_enabled,
            checked=lambda item: get_config("general.enabled", True),
            default=True
        ),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Statistics", show_stats),
        pystray.MenuItem("Settings...", open_settings),
        pystray.MenuItem("Personal Dictionary", manage_dictionary),
        pystray.MenuItem("Edit config file", open_config),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Quit", quit_app),
    )


def launch_settings() -> None:
    """Open the settings window detached (no console)."""
    import subprocess
    import sys
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe")
    python = str(pythonw if pythonw.exists() else exe)
    try:
        subprocess.Popen(
            [python, "-m", "autocorrect.settings_ui"],
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception as e:
        logger.error(f"Failed to open settings: {e}")


def update_icon_state(enabled: bool) -> None:
    """Update tray icon based on enabled state."""
    global _tray_icon
    if _tray_icon:
        _tray_icon.icon = create_icon(enabled)
        _tray_icon.title = f"AutoCorrect - {'Enabled' if enabled else 'Disabled'}"


def run_tray(on_quit: Callable[[], None] = None) -> None:
    """Run the system tray icon (blocking)."""
    global _tray_icon, _tray_thread, _on_quit_callback, _engine

    _on_quit_callback = on_quit

    config = load_config()
    enabled = config.get("general", {}).get("enabled", True)

    # Create icon
    icon_img = create_icon(enabled)

    # Create menu (build_menu returns a Menu when called with an icon)
    # We need to create a dummy icon first to build the menu
    dummy_icon = pystray.Icon("dummy", create_icon(enabled))
    menu = build_menu(dummy_icon)

    # Create tray icon
    _tray_icon = pystray.Icon(
        "autocorrect",
        icon_img,
        f"AutoCorrect - {'Enabled' if enabled else 'Disabled'}",
        menu
    )

    # Run in thread to allow non-blocking setup
    def run_icon():
        try:
            _tray_icon.run()
        except Exception as e:
            logger.error(f"Tray icon error: {e}")

    _tray_thread = threading.Thread(target=run_icon, daemon=True)
    _tray_thread.start()

    # Wait for thread to finish (when quit is called)
    _tray_thread.join()


def stop_tray() -> None:
    """Stop the tray icon."""
    global _tray_icon, _tray_thread
    if _tray_icon:
        _tray_icon.stop()
    if _tray_thread:
        _tray_thread.join(timeout=2)


def set_engine(engine) -> None:
    """Set reference to correction engine for stats."""
    global _engine
    _engine = engine


def notify(title: str, message: str) -> None:
    """Show a notification."""
    global _tray_icon
    if _tray_icon:
        try:
            _tray_icon.notify(message, title)
        except Exception:
            pass