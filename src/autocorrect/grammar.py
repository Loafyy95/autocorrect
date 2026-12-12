"""Offline sentence-level grammar checking via LanguageTool.

Uses a portable JRE bundled in the app directory (no PATH or admin setup).
"""

import os
import shutil
import threading
import time
import zipfile
from pathlib import Path

from .constants import APP_DIR
from .utils import get_logger

logger = get_logger(__name__)

JRE_DIR = APP_DIR / "jre21"
JRE_URL = "https://api.adoptium.net/v3/binary/latest/21/ga/windows/x64/jre/hotspot/normal/eclipse"

_lock = threading.Lock()
_jre_lock = threading.Lock()
_tool = None
_unavailable = False
_last_start_failure = 0.0  # backoff: don't retry a failing JVM every sentence
_START_RETRY_SECONDS = 60


def jre_present() -> bool:
    return (JRE_DIR / "bin" / "java.exe").exists()


def ensure_jre() -> bool:
    """Download and extract the portable JRE once (first run)."""
    if jre_present():
        return True
    with _jre_lock:
        if jre_present():
            return True
        try:
            import requests
            logger.info("Downloading Java runtime (one-time, ~45 MB)...")
            resp = requests.get(
                JRE_URL, stream=True, timeout=60,
                headers={"User-Agent": "autocorrect-win"},
            )
            resp.raise_for_status()
            zip_path = APP_DIR / "jre21.zip"
            with open(zip_path, "wb") as f:
                for chunk in resp.iter_content(chunk_size=1 << 20):
                    if chunk:
                        f.write(chunk)
            tmp = APP_DIR / "jre21.tmp"
            shutil.rmtree(tmp, ignore_errors=True)
            with zipfile.ZipFile(zip_path) as z:
                z.extractall(tmp)
            inner = next(p for p in tmp.iterdir() if p.is_dir())
            shutil.rmtree(JRE_DIR, ignore_errors=True)
            shutil.move(str(inner), str(JRE_DIR))
            shutil.rmtree(tmp, ignore_errors=True)
            zip_path.unlink(missing_ok=True)
            logger.info("Java runtime installed")
            return True
        except Exception as e:
            logger.warning(f"Java runtime download failed: {e}")
            return False


def _prepare_java() -> None:
    """Point subprocesses (LanguageTool) at the bundled JRE when present."""
    java_bin = JRE_DIR / "bin"
    if java_bin.exists():
        os.environ["JAVA_HOME"] = str(JRE_DIR)
        path = os.environ.get("PATH", "")
        if str(java_bin) not in path:
            os.environ["PATH"] = str(java_bin) + os.pathsep + path


def _get_tool():
    global _tool, _unavailable, _last_start_failure
    if _unavailable:
        return None
    if _tool is not None:
        return _tool
    if time.time() - _last_start_failure < _START_RETRY_SECONDS:
        return None  # back off after a failed JVM start / download
    with _lock:
        if _tool is not None:
            return _tool
        if _unavailable:
            return None
        try:
            _prepare_java()
            import language_tool_python
        except ImportError as e:
            logger.warning(f"language_tool_python not installed: {e}")
            _unavailable = True  # permanent: package missing
            return None
        try:
            _tool = language_tool_python.LanguageTool("en-US")
            logger.info("LanguageTool started")
        except Exception as e:
            # transient (e.g. JRE still downloading) — retry after the backoff
            logger.warning(f"LanguageTool start failed (will retry later): {e}")
            _tool = None
            _last_start_failure = time.time()
        return _tool


def correct(text: str) -> str:
    """Return the corrected sentence, or the input unchanged if unavailable."""
    if not jre_present():
        return text  # cheap check; JRE is provisioned in the background
    tool = _get_tool()
    if tool is None:
        return text
    try:
        return tool.correct(text)
    except Exception as e:
        logger.debug(f"Grammar check failed: {e}")
        return text


def warm_up() -> None:
    """Start LanguageTool in the background so the first check is fast."""
    if not _unavailable:
        threading.Thread(target=_get_tool, name="GrammarWarmup", daemon=True).start()


def is_available() -> bool:
    """True if LanguageTool can be started (bundled JRE present and package installed)."""
    if (JRE_DIR / "bin" / "java.exe").exists():
        try:
            import language_tool_python  # noqa: F401
            return True
        except ImportError:
            return False
    return False
