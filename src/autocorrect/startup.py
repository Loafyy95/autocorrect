"""Windows startup registration for autocorrect."""

import sys
import winreg
from pathlib import Path

from .constants import REGISTRY_RUN_KEY, REGISTRY_VALUE_NAME
from .utils import get_logger, is_admin

logger = get_logger(__name__)


def get_executable_path() -> str:
    """Get the path to run autocorrect."""
    # If running from source, use python -m autocorrect
    # If running from installed package, use the entry point
    if getattr(sys, 'frozen', False):
        # PyInstaller/frozen executable
        return f'"{sys.executable}"'
    else:
        # pythonw.exe: no console window flashing at every logon
        python_exe = Path(sys.executable)
        pythonw = python_exe.with_name("pythonw.exe")
        if pythonw.exists():
            python_exe = pythonw
        return f'"{python_exe}" -m autocorrect'


def register_startup() -> bool:
    """Register autocorrect to run at user login."""
    try:
        exe_path = get_executable_path()

        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            REGISTRY_RUN_KEY,
            0,
            winreg.KEY_SET_VALUE
        )
        winreg.SetValueEx(key, REGISTRY_VALUE_NAME, 0, winreg.REG_SZ, exe_path)
        winreg.CloseKey(key)

        logger.info(f"Registered startup: {exe_path}")
        return True
    except Exception as e:
        logger.error(f"Failed to register startup: {e}")
        return False


def unregister_startup() -> bool:
    """Remove autocorrect from startup."""
    try:
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            REGISTRY_RUN_KEY,
            0,
            winreg.KEY_SET_VALUE
        )
        winreg.DeleteValue(key, REGISTRY_VALUE_NAME)
        winreg.CloseKey(key)

        logger.info("Unregistered startup")
        return True
    except FileNotFoundError:
        logger.info("Startup entry not found (already removed)")
        return True
    except Exception as e:
        logger.error(f"Failed to unregister startup: {e}")
        return False


def is_registered_startup() -> bool:
    """Check if autocorrect is registered at startup."""
    try:
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            REGISTRY_RUN_KEY,
            0,
            winreg.KEY_READ
        )
        value, _ = winreg.QueryValueEx(key, REGISTRY_VALUE_NAME)
        winreg.CloseKey(key)
        return "autocorrect" in value.lower()
    except FileNotFoundError:
        return False
    except Exception:
        return False


def register_task_scheduler() -> bool:
    """Register as a Task Scheduler task (fallback, more robust)."""
    try:
        import subprocess
        exe_path = get_executable_path()

        # Create task XML
        task_name = "AutoCorrect"
        xml = f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>AutoCorrect - System-wide autocorrect service</Description>
    <Author>{__import__('getpass').getuser()}</Author>
  </RegistrationInfo>
  <Triggers>
    <LogonTrigger>
      <Enabled>true</Enabled>
    </LogonTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings>
      <StopOnIdleEnd>true</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>7</Priority>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{exe_path}</Command>
    </Exec>
  </Actions>
</Task>"""

        # Write XML to temp file and import
        import tempfile
        with tempfile.NamedTemporaryFile(mode='w', suffix='.xml', delete=False, encoding='utf-16') as f:
            f.write(xml)
            xml_path = f.name

        result = subprocess.run(
            ['schtasks', '/Create', '/TN', task_name, '/XML', xml_path, '/F'],
            capture_output=True, text=True
        )

        import os
        os.unlink(xml_path)

        if result.returncode == 0:
            logger.info("Registered Task Scheduler task")
            return True
        else:
            logger.warning(f"Task Scheduler registration failed: {result.stderr}")
            return False
    except Exception as e:
        logger.error(f"Task Scheduler registration error: {e}")
        return False


def unregister_task_scheduler() -> bool:
    """Remove Task Scheduler task."""
    try:
        import subprocess
        result = subprocess.run(
            ['schtasks', '/Delete', '/TN', 'AutoCorrect', '/F'],
            capture_output=True, text=True
        )
        return result.returncode == 0
    except Exception:
        return False


def ensure_startup() -> bool:
    """Ensure startup is registered (Registry + Task Scheduler fallback)."""
    reg_ok = register_startup()
    task_ok = register_task_scheduler()
    return reg_ok or task_ok


def remove_startup() -> bool:
    """Remove all startup registrations."""
    reg_ok = unregister_startup()
    task_ok = unregister_task_scheduler()
    return reg_ok and task_ok