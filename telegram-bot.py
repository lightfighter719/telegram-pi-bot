#!/usr/bin/env python3

import os
import hashlib
import signal
import asyncio
import logging
from datetime import datetime
from pathlib import Path

from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
)
from telegram.constants import ParseMode
from telegram.error import BadRequest, NetworkError, TimedOut
import usb_monitor
import snapshot

from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)

# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
_raw_owner_id = os.getenv("TELEGRAM_OWNER_ID", "").strip()
OWNER_ID = int(_raw_owner_id) if _raw_owner_id.isdigit() else 0

HOME = str(Path.home())
INBOX_DIR = Path.home() / "inbox"
COMMAND_TIMEOUT = 60
TELEGRAM_MAX_LEN = 4096
OUTPUT_LIMIT = 3400
MAX_TG_SEND_BYTES = 50 * 1024 * 1024
MAX_TG_RECV_BYTES = 20 * 1024 * 1024

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(message)s",
    level=logging.INFO,
)

# Prevent HTTP request URLs and credentials from appearing in logs.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

logger = logging.getLogger("lockbox-telegram")


# --------------------------------------------------
# SECURITY
# --------------------------------------------------

def authorized(update: Update) -> bool:
    user = update.effective_user
    return bool(user and OWNER_ID and user.id == OWNER_ID)


# --------------------------------------------------
# KEYBOARDS
# --------------------------------------------------

def main_keyboard():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("ADB", callback_data="menu:devices"),
            InlineKeyboardButton("FASTBOOT", callback_data="menu:fastboot"),
        ],
        [
            InlineKeyboardButton("MTK", callback_data="menu:mtk"),
            InlineKeyboardButton("EDL / ODIN", callback_data="menu:chipset"),
        ],
        [
            InlineKeyboardButton("iPHONE", callback_data="menu:iphone"),
            InlineKeyboardButton("LKNIFE", callback_data="menu:lknife"),
        ],
        [
            InlineKeyboardButton("MSFC", callback_data="menu:msfc"),
            InlineKeyboardButton("USB MONITOR", callback_data="menu:usb"),
        ],
        [
            InlineKeyboardButton("TERMINAL", callback_data="terminal"),
            InlineKeyboardButton("SYSTEM", callback_data="menu:system"),
        ],
        [
            InlineKeyboardButton("POWER", callback_data="menu:power"),
            InlineKeyboardButton("REFRESH STATUS", callback_data="run:main:status"),
        ],
        [
            InlineKeyboardButton("FILE MANAGER", url="https://lockbox.jessejesse.com/files/"),
            InlineKeyboardButton("COMMAND REFERENCE", callback_data="commands"),
        ],
    ])


def submenu_keyboard(section):
    menus = {
        "mtk": [
            [
                InlineKeyboardButton("DETECT DEVICES", callback_data="run:mtk:devices"),
                InlineKeyboardButton("BROM / PRELOADER", callback_data="run:mtk:scan"),
            ],
            [
                InlineKeyboardButton("MTK HELP", callback_data="run:mtk:help"),
                InlineKeyboardButton("ENVIRONMENT", callback_data="run:mtk:environment"),
            ],
            [
                InlineKeyboardButton("USB HARDWARE", callback_data="run:mtk:usb"),
            ],
        ],

        "fastboot": [
            [
                InlineKeyboardButton("DETECT DEVICES", callback_data="run:fastboot:devices"),
                InlineKeyboardButton("BOOTLOADER INFO", callback_data="run:fastboot:info"),
            ],
            [
                InlineKeyboardButton("GETVAR ALL", callback_data="run:fastboot:getvar"),
                InlineKeyboardButton("FASTBOOT VERSION", callback_data="run:fastboot:version"),
            ],
            [
                InlineKeyboardButton("REBOOT SYSTEM", callback_data="run:fastboot:reboot"),
                InlineKeyboardButton("REBOOT BOOTLOADER", callback_data="run:fastboot:bootloader"),
            ],
            [
                InlineKeyboardButton("ADB → BOOTLOADER", callback_data="run:fastboot:adb_bootloader"),
                InlineKeyboardButton("ADB → RECOVERY", callback_data="run:fastboot:adb_recovery"),
            ],
        ],

        "chipset": [
            [
                InlineKeyboardButton("MOBILE MODE SCAN", callback_data="run:chipset:scan"),
                InlineKeyboardButton("QUALCOMM EDL (9008)", callback_data="run:chipset:edl"),
            ],
            [
                InlineKeyboardButton("EDL PRINTGPT", callback_data="run:chipset:edl_gpt"),
                InlineKeyboardButton("EDL HELP", callback_data="run:chipset:edl_help"),
            ],
            [
                InlineKeyboardButton("ADB → EDL", callback_data="run:chipset:adb_edl"),
                InlineKeyboardButton("SAMSUNG HEIMDALL", callback_data="run:chipset:heimdall_detect"),
            ],
            [
                InlineKeyboardButton("PRINT PIT", callback_data="run:chipset:heimdall_pit"),
                InlineKeyboardButton("HEIMDALL VERSION", callback_data="run:chipset:heimdall_version"),
            ],
        ],

        "msfc": [
            [
                InlineKeyboardButton("MSF VERSION", callback_data="run:msfc:version"),
                InlineKeyboardButton("DB STATUS", callback_data="run:msfc:dbstatus"),
            ],
            [
                InlineKeyboardButton("START DB", callback_data="run:msfc:dbstart"),
                InlineKeyboardButton("STOP DB", callback_data="run:msfc:dbstop"),
            ],
            [
                InlineKeyboardButton("LOOT & LOGS", callback_data="run:msfc:loot"),
                InlineKeyboardButton("MSF PROCESSES", callback_data="run:msfc:processes"),
            ],
        ],

        "lknife": [
            [
                InlineKeyboardButton("HEALTH CHECK", callback_data="run:lknife:health"),
                InlineKeyboardButton("DOCTOR", callback_data="run:lknife:doctor"),
            ],
            [
                InlineKeyboardButton("DEVICE LIST", callback_data="run:lknife:devices"),
                InlineKeyboardButton("VERSION", callback_data="run:lknife:version"),
            ],
            [
                InlineKeyboardButton("LKNIFE HELP", callback_data="run:lknife:help"),
            ],
        ],

        "system": [
            [
                InlineKeyboardButton("CPU", callback_data="run:system:cpu"),
                InlineKeyboardButton("MEMORY", callback_data="run:system:memory"),
            ],
            [
                InlineKeyboardButton("TEMPERATURE", callback_data="run:system:temp"),
                InlineKeyboardButton("PROCESSES", callback_data="run:system:processes"),
            ],
            [
                InlineKeyboardButton("DISK SPACE", callback_data="run:system:disk"),
                InlineKeyboardButton("UPTIME", callback_data="run:system:uptime"),
            ],
            [
                InlineKeyboardButton("NETWORK TEST", callback_data="run:system:nettest"),
                InlineKeyboardButton("UPDATES", callback_data="run:system:updates"),
            ],
            [
                InlineKeyboardButton("SERVICES", callback_data="menu:services"),
                InlineKeyboardButton("RECENT LOGS", callback_data="run:system:logs"),
            ],
        ],

        "devices": [
            [
                InlineKeyboardButton("DETECT DEVICES", callback_data="run:devices:detect"),
                InlineKeyboardButton("DEVICE INFO", callback_data="run:devices:info"),
            ],
            [
                InlineKeyboardButton("ANDROID VERSION", callback_data="run:devices:version"),
                InlineKeyboardButton("INSTALLED APPS", callback_data="run:devices:packages"),
            ],
            [
                InlineKeyboardButton("ADB STATUS", callback_data="run:devices:status"),
                InlineKeyboardButton("CASE SNAPSHOT", callback_data="action:snapshot"),
            ],
            [
                InlineKeyboardButton("USB DEVICES", callback_data="run:devices:usb"),
                InlineKeyboardButton("NETWORK", callback_data="run:devices:network"),
            ],
        ],

        "iphone": [
            [
                InlineKeyboardButton("USB DETECTION", callback_data="run:iphone:usb"),
                InlineKeyboardButton("CONNECTED DEVICES", callback_data="run:iphone:devices"),
            ],
            [
                InlineKeyboardButton("DEVICE INFO", callback_data="run:iphone:info"),
                InlineKeyboardButton("DFU / RECOVERY", callback_data="run:iphone:dfu"),
            ],
            [
                InlineKeyboardButton("PAIR DEVICE", callback_data="run:iphone:pair"),
                InlineKeyboardButton("VALIDATE PAIR", callback_data="run:iphone:validate"),
            ],
            [
                InlineKeyboardButton("EXIT RECOVERY", callback_data="run:iphone:exit_recovery"),
                InlineKeyboardButton("USBMUXD STATUS", callback_data="run:iphone:usbmuxd"),
            ],
            [
                InlineKeyboardButton("PALERA1N STATUS", callback_data="run:iphone:palera1n"),
                InlineKeyboardButton("COMPATIBILITY", callback_data="run:iphone:compat"),
            ],
            [
                InlineKeyboardButton("CASE SNAPSHOT", callback_data="action:snapshot"),
            ],
        ],

        "services": [
            [
                InlineKeyboardButton("LOCKBOX BOT", callback_data="run:services:bot"),
                InlineKeyboardButton("LOCKBOX API", callback_data="run:services:api"),
            ],
            [
                InlineKeyboardButton("CLOUDFLARED", callback_data="run:services:cloudflared"),
                InlineKeyboardButton("APACHE", callback_data="run:services:apache"),
            ],
            [
                InlineKeyboardButton("FAILED SERVICES", callback_data="run:services:failed"),
            ],
        ],

        "usb": [
            [
                InlineKeyboardButton("LIVE INVENTORY", callback_data="run:usb:inventory"),
                InlineKeyboardButton("MOBILE MODES", callback_data="run:usb:modes"),
            ],
            [
                InlineKeyboardButton("EVENT HISTORY", callback_data="run:usb:history"),
                InlineKeyboardButton("EVENT STATISTICS", callback_data="run:usb:stats"),
            ],
            [
                InlineKeyboardButton("KERNEL DIAGNOSTICS", callback_data="run:usb:errors"),
                InlineKeyboardButton("EXPORT & SEND CSV", callback_data="send:usb_csv"),
            ],
            [
                InlineKeyboardButton("CASE SNAPSHOT", callback_data="action:snapshot"),
            ],
        ],

        "power": [
            [
                InlineKeyboardButton("REBOOT", callback_data="confirm:reboot"),
                InlineKeyboardButton("SHUTDOWN", callback_data="confirm:shutdown"),
            ],
        ],
    }

    # Copy the rows so repeated menu openings do not duplicate buttons.
    rows = list(menus.get(section, []))

    parent_map = {
        "services": "menu:system",
    }
    back_target = parent_map.get(section)
    if back_target:
        rows.append([
            InlineKeyboardButton("BACK", callback_data=back_target),
            InlineKeyboardButton("HOME", callback_data="home"),
        ])
    else:
        rows.append([
            InlineKeyboardButton("HOME", callback_data="home"),
        ])

    return InlineKeyboardMarkup(rows)


def power_confirmation_keyboard(action):
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                "CONFIRM",
                callback_data=f"power:{action}:yes",
            ),
            InlineKeyboardButton(
                "CANCEL",
                callback_data="menu:power",
            ),
        ],
        [
            InlineKeyboardButton("HOME", callback_data="home"),
        ],
    ])


# --------------------------------------------------
# MENU CONTENT
# --------------------------------------------------

MENU_TEXT = {
    "main": (
        "LOCKBOX CONTROL CENTER\n\n"
        "Select a tool below.\n\n"
        "Lockbox terminal is available "
        "send command direct to Bot"
    ),

    "mtk": (
        "MTKCLIENT CONTROL CENTER\n\n"
        "MediaTek BROM / Preloader diagnostics and tools.\n\n"
        "Select an operation below."
    ),

    "fastboot": (
        "FASTBOOT & BOOTLOADER CONTROL\n\n"
        "Android Fastboot detection, bootloader variables, and reboot modes.\n\n"
        "Select an operation below."
    ),

    "chipset": (
        "CHIPSET & FLASH MODES\n\n"
        "Qualcomm EDL (9008), Samsung Download (Heimdall/Odin), and USB boot-mode detection.\n\n"
        "Select an operation below."
    ),

    "system": "SYSTEM DIAGNOSTICS\n\nCPU, memory, disk, temperature, logs, and services.",

    "devices": "ADB CONTROL\n\nAndroid Debug Bridge.",

    "iphone": (
        "iPHONE CONTROL\n\n"
        "Apple device diagnostics and palera1n compatibility.\n\n"
        "Connect your iPhone using USB, unlock it, and approve "
        "the Trust This Computer prompt if requested.\n\n"
        "Select a diagnostic below."
    ),

    "msfc": (
        "MSFC CONTROL\n\n"
        "Metasploit Framework status, database, and logs.\n\n"
        "Select an operation below."
    ),

    "lknife": (
        "LKNIFE CONTROL\n\n"
        "LockKnife Android forensics and diagnostics.\n\n"
        "Select an operation below."
    ),

    "services": "SERVICE MANAGEMENT\n\nSelect a service to inspect.",

    "usb": (
        "USB EVENT MONITOR\n\n"
        "Full USB device event logging. Important device connections and "
        "disconnects generate Telegram alerts. Routine hub activity is logged silently.\n\n"
        "Select a diagnostic below."
    ),
    "power": "POWER MANAGEMENT\n\nReboot and shutdown require confirmation.",
}


# --------------------------------------------------
# TERMINAL EXECUTION
# --------------------------------------------------

async def execute_command(command: str) -> str:
    process = None

    try:
        process = await asyncio.create_subprocess_shell(
            command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            cwd=HOME,
            start_new_session=True,
        )

        output, _ = await asyncio.wait_for(
            process.communicate(),
            timeout=COMMAND_TIMEOUT,
        )

        result = output.decode(
            "utf-8",
            errors="replace",
        ).strip()

        if not result:
            result = f"Command completed (exit code {process.returncode})."

        return result

    except asyncio.TimeoutError:
        if process:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            await process.wait()

        return f"ERROR: Command timed out after {COMMAND_TIMEOUT} seconds."

    except Exception as error:
        logger.exception("Command execution failed")
        return f"ERROR: {error}"


def escape_html(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def chunk_escaped_html(text: str, max_len: int) -> list[str]:
    """Split text into HTML-escaped chunks that each fit within max_len."""
    chunks = []
    buf = []
    buf_len = 0

    for ch in text:
        esc = escape_html(ch)
        if buf_len + len(esc) > max_len and buf:
            chunks.append("".join(buf))
            buf = [esc]
            buf_len = len(esc)
        else:
            buf.append(esc)
            buf_len += len(esc)

    if buf:
        chunks.append("".join(buf))

    return chunks or [""]


def truncate_escaped_html(text: str, max_len: int) -> str:
    """Escape text for HTML and truncate safely within max_len."""
    suffix = "\n\n[Output truncated]"
    escaped = escape_html(text)
    if len(escaped) <= max_len:
        return escaped

    budget = max(0, max_len - len(suffix))
    out = []
    out_len = 0
    for ch in text:
        esc = escape_html(ch)
        if out_len + len(esc) > budget:
            break
        out.append(esc)
        out_len += len(esc)
    return "".join(out) + suffix


async def safe_edit_message_text(query, text: str, **kwargs):
    try:
        await query.edit_message_text(text=text, **kwargs)
    except BadRequest as error:
        if "Message is not modified" not in str(error):
            raise


async def send_output(update: Update, output: str):
    if not output:
        output = "No output returned."

    # Reserve room for <pre></pre> wrapper (11 chars).
    for escaped_chunk in chunk_escaped_html(output, TELEGRAM_MAX_LEN - 100):
        await update.effective_message.reply_text(
            f"<pre>{escaped_chunk}</pre>",
            parse_mode=ParseMode.HTML,
        )


# --------------------------------------------------
# BUTTON ACTIONS
# --------------------------------------------------

ACTIONS = {
    "main": {
        "status": "hostname && hostname -I && uptime",
    },

    "mtk": {
        "devices": (
            "cd /home/mtkclient && "
            "/home/mtkclient/.venv/bin/python mtk.py devices 2>&1"
        ),
        "scan": (
            "echo '===== MEDIATEK USB SCAN (0e8d:*) ====='; "
            "out=\"$(lsusb -d 0e8d: 2>&1)\"; "
            "if [ -z \"$out\" ]; then "
            "echo 'No MediaTek USB device detected (BROM 0e8d:0003 / Preloader 0e8d:2000).'; "
            "else echo \"$out\"; fi"
        ),
        "help": (
            "cd /home/mtkclient && "
            "/home/mtkclient/.venv/bin/python mtk.py --help 2>&1"
        ),
        "environment": (
            "echo '===== MTKCLIENT DIRECTORY ====='; "
            "ls -ld /home/mtkclient; "
            "echo; "
            "echo '===== MTKCLIENT SCRIPT ====='; "
            "ls -l /home/mtkclient/mtk.py; "
            "echo; "
            "echo '===== VIRTUAL ENVIRONMENT ====='; "
            "ls -l /home/mtkclient/.venv/bin/python; "
            "echo; "
            "echo '===== PYTHON VERSION ====='; "
            "/home/mtkclient/.venv/bin/python --version"
        ),
        "usb": (
            "echo '===== USB HARDWARE ====='; "
            "lsusb 2>&1; "
            "echo; "
            "echo '===== USB TREE ====='; "
            "lsusb -t 2>&1"
        ),
    },

    "fastboot": {
        "devices": (
            "echo '===== CONNECTED FASTBOOT DEVICES ====='; "
            "out=\"$(fastboot devices -l 2>&1)\"; "
            "if [ -z \"$out\" ]; then echo 'No Fastboot devices detected.'; else echo \"$out\"; fi"
        ),
        "info": (
            "if [ -z \"$(fastboot devices 2>/dev/null)\" ]; then "
            "echo 'No Fastboot device detected.'; "
            "else "
            "echo '===== FASTBOOT BOOTLOADER INFO ====='; "
            "for var in product variant unlocked secure current-slot serialno; do "
            "fastboot getvar \"$var\" 2>&1 | head -n 1; "
            "done; fi"
        ),
        "getvar": (
            "if [ -z \"$(fastboot devices 2>/dev/null)\" ]; then "
            "echo 'No Fastboot device detected.'; "
            "else fastboot getvar all 2>&1; fi"
        ),
        "version": "fastboot --version 2>&1",
        "reboot": (
            "if [ -z \"$(fastboot devices 2>/dev/null)\" ]; then "
            "echo 'No Fastboot device detected.'; "
            "else fastboot reboot 2>&1; fi"
        ),
        "bootloader": (
            "if [ -z \"$(fastboot devices 2>/dev/null)\" ]; then "
            "echo 'No Fastboot device detected.'; "
            "else fastboot reboot bootloader 2>&1; fi"
        ),
        "adb_bootloader": (
            "serial=\"$(adb devices | awk 'NR>1 && $2==\"device\" {print $1; exit}')\"; "
            "if [ -z \"$serial\" ]; then echo 'No authorized ADB device detected.'; "
            "else echo \"Rebooting $serial into bootloader...\"; adb -s \"$serial\" reboot bootloader 2>&1; fi"
        ),
        "adb_recovery": (
            "serial=\"$(adb devices | awk 'NR>1 && $2==\"device\" {print $1; exit}')\"; "
            "if [ -z \"$serial\" ]; then echo 'No authorized ADB device detected.'; "
            "else echo \"Rebooting $serial into recovery...\"; adb -s \"$serial\" reboot recovery 2>&1; fi"
        ),
    },

    "chipset": {
        "scan": "/home/lockboxpi/lockbox-telegram/venv/bin/python /home/lockboxpi/lockbox-telegram/usb_monitor.py modes",
        "edl": (
            "echo '===== QUALCOMM EDL (05c6:9008) ====='; "
            "edl_dev=\"$(lsusb -d 05c6:9008 2>&1)\"; "
            "if [ -n \"$edl_dev\" ]; then echo \"EDL 9008 DETECTED: $edl_dev\"; "
            "else echo 'No Qualcomm EDL (9008) device detected.'; fi; "
            "echo; "
            "echo '===== ALL QUALCOMM USB (05c6:*) ====='; "
            "q_all=\"$(lsusb -d 05c6: 2>&1)\"; "
            "if [ -n \"$q_all\" ]; then echo \"$q_all\"; else echo 'None'; fi; "
            "echo; "
            "echo '===== EDL CLI STATUS ====='; "
            "ls -l /usr/local/bin/edl /home/lockboxpi/edl/.venv/bin/edl 2>&1"
        ),
        "edl_gpt": (
            "if [ -z \"$(lsusb -d 05c6:9008 2>/dev/null)\" ]; then "
            "echo 'No Qualcomm EDL (05c6:9008) device detected.'; "
            "else /home/lockboxpi/edl/.venv/bin/edl printgpt 2>&1; fi"
        ),
        "edl_help": "/home/lockboxpi/edl/.venv/bin/edl --help 2>&1",
        "adb_edl": (
            "serial=\"$(adb devices | awk 'NR>1 && $2==\"device\" {print $1; exit}')\"; "
            "if [ -z \"$serial\" ]; then echo 'No authorized ADB device detected.'; "
            "else echo \"Rebooting $serial into EDL (9008)...\"; adb -s \"$serial\" reboot edl 2>&1; fi"
        ),
        "heimdall_detect": (
            "echo '===== SAMSUNG DOWNLOAD / ODIN MODE ====='; "
            "lsusb -d 04e8:685d 2>&1 || true; "
            "heimdall detect --no-reboot 2>&1"
        ),
        "heimdall_pit": (
            "if heimdall detect --no-reboot >/dev/null 2>&1; then "
            "heimdall print-pit --no-reboot 2>&1; "
            "else echo 'No Samsung device detected in Download (Odin) mode.'; fi"
        ),
        "heimdall_version": "heimdall version 2>&1",
    },

    "msfc": {
        "version": "msfconsole --version 2>&1",
        "dbstatus": "msfdb status 2>&1",
        "dbstart": "msfdb start 2>&1",
        "dbstop": "msfdb stop 2>&1",
        "loot": (
            "echo '===== MSF LOOT ====='; "
            "ls -lah ~/.msf4/loot 2>&1; "
            "echo; "
            "echo '===== MSF LOGS ====='; "
            "ls -lah ~/.msf4/logs 2>&1"
        ),
        "processes": (
            "echo '===== METASPLOIT PROCESSES ====='; "
            "pgrep -af 'msf|postgres' 2>&1 || echo 'No Metasploit processes running.'"
        ),
    },

    "lknife": {
        "health": "$HOME/.local/bin/lockknife health 2>&1",
        "doctor": "$HOME/.local/bin/lockknife doctor 2>&1",
        "devices": "$HOME/.local/bin/lockknife device list 2>&1",
        "version": "$HOME/.local/bin/lockknife --version 2>&1",
        "help": "$HOME/.local/bin/lockknife --help 2>&1",
    },

    "system": {
        "cpu": "top -bn1 | head -n 12",
        "memory": "free -h",
        "temp": (
            "vcgencmd measure_temp 2>/dev/null "
            "|| cat /sys/class/thermal/thermal_zone0/temp"
        ),
        "processes": "ps aux --sort=-%cpu | head -n 12",
        "disk": "df -hT",
        "uptime": "uptime -p && uptime",
        "nettest": (
            "hostname -I; "
            "ping -c 3 -W 2 1.1.1.1"
        ),
        "updates": "apt list --upgradable 2>/dev/null",
        "logs": "journalctl -n 30 --no-pager",
    },

    "devices": {
        "detect": (
            "echo '===== CONNECTED ADB DEVICES ====='; "
            "adb devices -l 2>&1"
        ),

        "info": (
            "serial=\"$(adb devices | awk 'NR>1 && $2==\"device\" {print $1; exit}')\"; "
            "if [ -z \"$serial\" ]; then "
            "echo 'No authorized ADB device detected.'; "
            "else "
            "echo \"===== DEVICE: $serial =====\"; "
            "for key in ro.product.manufacturer ro.product.model "
            "ro.product.device ro.build.version.release "
            "ro.build.version.sdk; do "
            "printf '%s: ' \"$key\"; "
            "adb -s \"$serial\" shell getprop \"$key\" 2>&1; "
            "done; fi"
        ),

        "version": (
            "serial=\"$(adb devices | awk 'NR>1 && $2==\"device\" {print $1; exit}')\"; "
            "if [ -z \"$serial\" ]; then "
            "echo 'No authorized ADB device detected.'; "
            "else "
            "echo \"===== ANDROID VERSION: $serial =====\"; "
            "adb -s \"$serial\" shell getprop ro.build.version.release; "
            "echo; "
            "echo '===== SDK LEVEL ====='; "
            "adb -s \"$serial\" shell getprop ro.build.version.sdk; "
            "echo; "
            "echo '===== BUILD ID ====='; "
            "adb -s \"$serial\" shell getprop ro.build.id; "
            "echo; "
            "echo '===== SECURITY PATCH ====='; "
            "adb -s \"$serial\" shell getprop ro.build.version.security_patch; "
            "fi"
        ),

        "packages": (
            "serial=\"$(adb devices | awk 'NR>1 && $2==\"device\" {print $1; exit}')\"; "
            "if [ -z \"$serial\" ]; then "
            "echo 'No authorized ADB device detected.'; "
            "else "
            "echo \"===== THIRD-PARTY INSTALLED PACKAGES: $serial =====\"; "
            "adb -s \"$serial\" shell pm list packages -3 2>&1; "
            "fi"
        ),

        "status": (
            "echo '===== ADB VERSION ====='; "
            "adb version 2>&1; "
            "echo; "
            "echo '===== ADB SERVER PROCESS ====='; "
            "pgrep -a adb 2>&1 || true; "
            "echo; "
            "echo '===== DEVICE CONNECTIONS ====='; "
            "adb devices -l 2>&1"
        ),

        "usb": "lsusb 2>&1",
        "network": "ip -brief address && ip route",
    },

    "iphone": {
        "usb": (
            "echo '===== USB HARDWARE ====='; "
            "lsusb 2>&1"
        ),

        "devices": (
            "echo '===== CONNECTED APPLE DEVICES ====='; "
            "idevice_id -l 2>&1"
        ),

        "info": (
            "echo '===== IPHONE DEVICE INFORMATION ====='; "
            "echo; "
            "for key in ProductType ProductVersion BuildVersion; do "
            "echo \"$key:\"; "
            "ideviceinfo -k \"$key\" 2>&1 || true; "
            "echo; "
            "done"
        ),

        "dfu": (
            "echo '===== APPLE DFU / RECOVERY SCAN ====='; "
            "dfu=\"$(lsusb -d 05ac:1227 2>&1)\"; "
            "rec=\"$(lsusb -d 05ac:1281 2>&1)\"; "
            "if [ -n \"$dfu\" ]; then echo \"DFU MODE: $dfu\"; fi; "
            "if [ -n \"$rec\" ]; then echo \"RECOVERY MODE: $rec\"; fi; "
            "if [ -z \"$dfu\" ] && [ -z \"$rec\" ]; then echo 'No Apple device in DFU (05ac:1227) or Recovery (05ac:1281).'; fi; "
            "echo; "
            "echo '===== IRECOVERY QUERY ====='; "
            "irecovery -q 2>&1 || true"
        ),

        "pair": (
            "echo '===== IPHONE PAIRING ====='; "
            "idevicepair pair 2>&1"
        ),

        "validate": (
            "echo '===== VALIDATE TRUST / PAIRING ====='; "
            "idevicepair validate 2>&1"
        ),

        "exit_recovery": (
            "if irecovery -m >/dev/null 2>&1; then "
            "echo 'Sending normal boot command via irecovery...'; "
            "irecovery -n 2>&1; "
            "else echo 'No Apple device detected in Recovery/DFU mode.'; fi"
        ),

        "usbmuxd": (
            "echo '===== USBMUXD SOCKET ====='; "
            "systemctl status usbmuxd.socket --no-pager -l 2>&1; "
            "echo; "
            "echo '===== USBMUXD SERVICE ====='; "
            "systemctl status usbmuxd --no-pager -l 2>&1"
        ),

        "palera1n": (
            "echo '===== PALERA1N INSTALLATION ====='; "
            "p=\"$(command -v palera1n 2>/dev/null || true)\"; "
            "if [ -z \"$p\" ] && [ -x \"$HOME/.local/bin/palera1n\" ]; "
            "then p=\"$HOME/.local/bin/palera1n\"; fi; "
            "if [ -n \"$p\" ]; then "
            "echo \"Location: $p\"; "
            "\"$p\" --version 2>&1; "
            "echo; file \"$p\"; "
            "else echo 'palera1n is not installed or not found in PATH.'; fi"
        ),

        "compat": (
            "echo '===== PALERA1N COMPATIBILITY ====='; "
            "product=\"$(ideviceinfo -k ProductType 2>/dev/null)\"; "
            "if [ -z \"$product\" ]; then "
            "echo 'No trusted iPhone detected.'; "
            "echo 'Connect, unlock, and trust this computer first.'; "
            "else "
            "echo \"Detected device: $product\"; "
            "case \"$product\" in "
            "iPhone8,*|iPhone9,*|iPhone10,*) "
            "echo 'Compatibility: SUPPORTED DEVICE GENERATION'; "
            "echo 'This product identifier belongs to an A8-A11 iPhone generation.';; "
            "*) "
            "echo 'Compatibility: NOT SUPPORTED'; "
            "echo 'This iPhone is outside palera1n checkm8 device support.';; "
            "esac; "
            "fi; "
            "echo; "
            "echo 'palera1n supports checkm8-compatible A8-A11 devices only.'"
        ),
    },

    "usb": {
        "inventory": "/home/lockboxpi/lockbox-telegram/venv/bin/python /home/lockboxpi/lockbox-telegram/usb_monitor.py inventory",
        "modes": "/home/lockboxpi/lockbox-telegram/venv/bin/python /home/lockboxpi/lockbox-telegram/usb_monitor.py modes",
        "history": "/home/lockboxpi/lockbox-telegram/venv/bin/python /home/lockboxpi/lockbox-telegram/usb_monitor.py history",
        "stats": "/home/lockboxpi/lockbox-telegram/venv/bin/python /home/lockboxpi/lockbox-telegram/usb_monitor.py stats",
        "errors": "/home/lockboxpi/lockbox-telegram/venv/bin/python /home/lockboxpi/lockbox-telegram/usb_monitor.py errors",
    },

    "services": {
        "bot": "systemctl status lockbox-telegram --no-pager -l",
        "api": "systemctl status lockbox-api --no-pager -l",
        "cloudflared": "systemctl status cloudflared --no-pager -l",
        "apache": "systemctl status apache2 --no-pager -l",
        "failed": "systemctl --failed --no-pager",
    },
}


# --------------------------------------------------
# COMMAND REFERENCE
# --------------------------------------------------

COMMANDS_FILE = Path.home() / "lockbox-commands.txt"
WEB_COMMANDS_URL = "https://lockbox.jessejesse.com/commands.html"

COMMAND_SECTIONS = {
    "mtk": ("MTKCLIENT", "[1] MTKCLIENT"),
    "adb": ("ADB", "[2] ADB"),
    "fastboot": ("FASTBOOT", "[3] FASTBOOT"),
    "edl": ("QUALCOMM EDL", "[4] QUALCOMM EDL"),
    "heimdall": ("SAMSUNG HEIMDALL", "[5] SAMSUNG HEIMDALL"),
    "iphone": ("iPHONE & iRECOVERY", "[6] IPHONE"),
    "palera1n": ("PALERA1N", "[7] PALERA1N"),
    "lockknife": ("LOCKKNIFE", "[8] LOCKKNIFE"),
    "msfc": ("METASPLOIT", "[9] METASPLOIT"),
    "usb": ("USB & SNAPSHOT", "[10] USB MONITOR"),
    "apk": ("APK TOOLS", "[11] APK / ANDROID ANALYSIS"),
    "availability": ("TOOL CHECK", "[12] TOOL AVAILABILITY"),
}


def command_reference_keyboard():
    rows = [
        [
            InlineKeyboardButton("OPEN INTERACTIVE WEB COMMANDS", url=WEB_COMMANDS_URL),
        ],
        [
            InlineKeyboardButton("ADB", callback_data="cmdref:adb"),
            InlineKeyboardButton("FASTBOOT", callback_data="cmdref:fastboot"),
        ],
        [
            InlineKeyboardButton("MTKCLIENT", callback_data="cmdref:mtk"),
            InlineKeyboardButton("QUALCOMM EDL", callback_data="cmdref:edl"),
        ],
        [
            InlineKeyboardButton("HEIMDALL", callback_data="cmdref:heimdall"),
            InlineKeyboardButton("iPHONE / DFU", callback_data="cmdref:iphone"),
        ],
        [
            InlineKeyboardButton("PALERA1N", callback_data="cmdref:palera1n"),
            InlineKeyboardButton("LOCKKNIFE", callback_data="cmdref:lockknife"),
        ],
        [
            InlineKeyboardButton("METASPLOIT", callback_data="cmdref:msfc"),
            InlineKeyboardButton("USB & SNAPSHOT", callback_data="cmdref:usb"),
        ],
        [
            InlineKeyboardButton("APK TOOLS", callback_data="cmdref:apk"),
            InlineKeyboardButton("TOOL CHECK", callback_data="cmdref:availability"),
        ],
        [
            InlineKeyboardButton("HOME", callback_data="home"),
        ],
    ]
    return InlineKeyboardMarkup(rows)


def format_command_section_html(heading: str, raw_lines: list[str]) -> str:
    """Format commands inside <code> tags so Telegram users can tap to copy."""
    out = [f"<b>{escape_html(heading)}</b>", "<i>Tap any command below to copy it.</i>", ""]
    for line in raw_lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("----"):
            if out and out[-1] != "":
                out.append("")
            continue
        if stripped.startswith("[") and "]" in stripped:
            continue
        if stripped.endswith(":"):
            out.append(f"<b>{escape_html(stripped)}</b>")
        else:
            out.append(f"<code>{escape_html(stripped)}</code>")

    text = "\n".join(out).strip()
    if len(text) > TELEGRAM_MAX_LEN - 50:
        text = text[:TELEGRAM_MAX_LEN - 80] + "\n..."
    return text


async def show_command_reference(query, section=None):
    if not COMMANDS_FILE.is_file():
        await safe_edit_message_text(
            query,
            "COMMAND REFERENCE FILE NOT FOUND.\n\n"
            f"Expected: {COMMANDS_FILE}",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("BACK", callback_data="commands")],
                [InlineKeyboardButton("HOME", callback_data="home")],
            ]),
        )
        return

    content = COMMANDS_FILE.read_text(errors="replace")

    if section:
        entry = COMMAND_SECTIONS.get(section)
        if not entry:
            await query.answer("Unknown command category", show_alert=True)
            return

        heading, marker = entry
        lines = content.splitlines()
        start = next(
            (i for i, line in enumerate(lines) if marker in line),
            None,
        )

        if start is None:
            result = f"<b>{escape_html(heading)}</b>\n\nSection not found in reference file."
        else:
            end = next(
                (
                    i for i in range(start + 1, len(lines))
                    if lines[i].startswith("====")
                ),
                len(lines),
            )
            result = format_command_section_html(heading, lines[start:end])

        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("OPEN INTERACTIVE WEB COMMANDS", url=WEB_COMMANDS_URL)],
            [
                InlineKeyboardButton("ALL CATEGORIES", callback_data="commands"),
                InlineKeyboardButton("HOME", callback_data="home"),
            ],
        ])
        await safe_edit_message_text(
            query,
            result,
            reply_markup=keyboard,
            parse_mode=ParseMode.HTML,
        )
        return

    result = (
        "<b>LOCKBOX COMMAND REFERENCE</b>\n\n"
        "Choose a category for <b>tap-to-copy</b> commands in Telegram, "
        "or open the searchable interactive Web Command Palette."
    )
    await safe_edit_message_text(
        query,
        result,
        reply_markup=command_reference_keyboard(),
        parse_mode=ParseMode.HTML,
    )


# --------------------------------------------------
# MENU DISPLAY
# --------------------------------------------------

async def show_menu(query, section="main"):
    text = MENU_TEXT.get(section, MENU_TEXT["main"])

    keyboard = (
        main_keyboard()
        if section == "main"
        else submenu_keyboard(section)
    )

    await safe_edit_message_text(
        query,
        text,
        reply_markup=keyboard,
    )


async def show_result(query, section, action):
    command = ACTIONS.get(section, {}).get(action)

    if not command:
        await query.answer("Unknown action", show_alert=True)
        return

    await query.answer("Running...")

    result = await execute_command(command)

    header = f"<b>LOCKBOX / {escape_html(section.upper())} / {escape_html(action.upper())}</b>\n\n"
    max_body = min(OUTPUT_LIMIT, TELEGRAM_MAX_LEN - len(header) - 20)
    escaped_body = truncate_escaped_html(result, max_body)
    text = f"{header}<pre>{escaped_body}</pre>"

    keyboard = (
        main_keyboard()
        if section == "main"
        else submenu_keyboard(section)
    )

    await safe_edit_message_text(
        query,
        text,
        reply_markup=keyboard,
        parse_mode=ParseMode.HTML,
    )


# --------------------------------------------------
# TELEGRAM COMMANDS
# --------------------------------------------------

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return

    if not authorized(update):
        await update.message.reply_text("ACCESS DENIED")
        return

    await update.message.reply_text(
        MENU_TEXT["main"],
        reply_markup=main_keyboard(),
    )


async def get_id(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.effective_user:
        return

    await update.message.reply_text(
        f"Your Telegram user ID: {update.effective_user.id}"
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return

    if not authorized(update):
        await update.message.reply_text("ACCESS DENIED")
        return

    await update.message.reply_text(
        "LOCKBOX PI TERMINAL\n\n"
        "/start - Main control panel\n"
        "/help - Help\n"
        "/id - Telegram user ID\n"
        "/terminal - Terminal instructions\n"
        "/pull <path> - Download a file from the Pi (up to 50 MB)\n"
        "/inbox - List uploaded files in ~/inbox\n"
        "/snapshot - Capture & zip connected device diagnostics\n\n"
        "Send any document to upload it into ~/inbox (up to 20 MB).\n"
        "Send Linux terminal commands directly in this chat.",
        reply_markup=main_keyboard(),
    )


def format_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{int(value)} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{size} B"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


async def pull_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return

    if not authorized(update):
        await update.message.reply_text("ACCESS DENIED")
        return

    raw = " ".join(context.args).strip() if context.args else ""
    if not raw:
        await update.message.reply_text(
            "Usage: /pull <file-path>\n\n"
            "Examples:\n"
            "/pull ~/lockbox-telegram/database/usb_events.csv\n"
            "/pull ~/inbox/app.apk"
        )
        return

    candidate = Path(raw).expanduser()
    if not candidate.is_absolute():
        candidate = Path(HOME) / candidate

    try:
        target = candidate.resolve(strict=True)
    except FileNotFoundError:
        await update.message.reply_text(f"File not found: {candidate}")
        return
    except OSError as error:
        await update.message.reply_text(f"Cannot access path: {error}")
        return

    if not target.is_file():
        await update.message.reply_text(f"Not a regular file: {target}")
        return

    size = target.stat().st_size
    if size == 0:
        await update.message.reply_text(f"File is empty (0 B) and cannot be sent: {target}")
        return

    if size > MAX_TG_SEND_BYTES:
        await update.message.reply_text(
            f"File too large for Telegram ({format_size(size)} > 50 MB).\n"
            f"Use the File Manager for large transfers.\n\nPath: {target}"
        )
        return

    try:
        with target.open("rb") as handle:
            await update.message.reply_document(
                document=handle,
                filename=target.name,
                caption=f"{target} ({format_size(size)})",
            )
    except Exception as error:
        logger.exception("Failed to send file %s", target)
        await update.message.reply_text(f"Failed to send file: {error}")


async def inbox_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return

    if not authorized(update):
        await update.message.reply_text("ACCESS DENIED")
        return

    INBOX_DIR.mkdir(parents=True, exist_ok=True)
    entries = sorted(
        (p for p in INBOX_DIR.iterdir() if p.is_file()),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )

    if not entries:
        await update.message.reply_text(
            f"INBOX EMPTY\n\nDirectory: {INBOX_DIR}\n"
            "Send any document in this chat to upload it."
        )
        return

    lines = [f"LOCKBOX INBOX ({len(entries)} files)", f"Directory: {INBOX_DIR}", ""]
    for item in entries[:30]:
        lines.append(f"- {item.name} ({format_size(item.stat().st_size)})")
    if len(entries) > 30:
        lines.append(f"... and {len(entries) - 30} more")

    await send_output(update, "\n".join(lines))


async def handle_upload(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.document:
        return

    if not authorized(update):
        await update.message.reply_text("ACCESS DENIED")
        return

    doc = update.message.document
    if doc.file_size and doc.file_size > MAX_TG_RECV_BYTES:
        await update.message.reply_text(
            f"Upload exceeds Telegram Bot API 20 MB download limit "
            f"({format_size(doc.file_size)}).\n"
            "Use the File Manager for larger files."
        )
        return

    INBOX_DIR.mkdir(parents=True, exist_ok=True)
    raw_name = Path(doc.file_name or f"upload_{doc.file_unique_id}").name
    safe_name = raw_name.lstrip(".") or f"upload_{doc.file_unique_id}"
    dest = INBOX_DIR / safe_name

    if dest.exists():
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        dest = INBOX_DIR / f"{dest.stem}_{stamp}{dest.suffix}"

    try:
        tg_file = await doc.get_file()
        await tg_file.download_to_drive(custom_path=str(dest))
        size = dest.stat().st_size
        digest = await asyncio.to_thread(sha256_file, dest)
    except Exception as error:
        logger.exception("Failed to save uploaded document")
        await update.message.reply_text(f"Upload failed: {error}")
        return

    tip = ""
    if dest.suffix.lower() == ".apk":
        tip = f"\n\nInstall via ADB:\n<code>adb install -r {escape_html(str(dest))}</code>"

    await update.message.reply_text(
        f"<b>UPLOAD SAVED</b>\n\n"
        f"Path: <code>{escape_html(str(dest))}</code>\n"
        f"Size: {format_size(size)}\n"
        f"SHA-256: <code>{digest}</code>{tip}",
        parse_mode=ParseMode.HTML,
    )


async def run_device_snapshot(reply_message, query=None):
    if query:
        await query.answer("Capturing snapshot...")
    else:
        await reply_message.reply_text("Capturing device case snapshot...")

    try:
        summary, zip_path = await asyncio.to_thread(snapshot.create_snapshot)
    except Exception as error:
        logger.exception("Device snapshot failed")
        err_msg = f"Snapshot failed: {error}"
        if query:
            await safe_edit_message_text(query, err_msg, reply_markup=main_keyboard())
        else:
            await reply_message.reply_text(err_msg)
        return

    size = zip_path.stat().st_size if zip_path.is_file() else 0
    if zip_path.is_file() and 0 < size <= MAX_TG_SEND_BYTES:
        try:
            with zip_path.open("rb") as handle:
                await reply_message.reply_document(
                    document=handle,
                    filename=zip_path.name,
                    caption=f"Case Snapshot ({format_size(size)})",
                )
        except Exception as error:
            logger.exception("Failed to send snapshot archive")
            summary += f"\n\nUnable to send zip: {error}"

    body = f"<b>LOCKBOX / CASE SNAPSHOT</b>\n\n<pre>{truncate_escaped_html(summary, OUTPUT_LIMIT)}</pre>"
    if query:
        await safe_edit_message_text(
            query,
            body,
            reply_markup=main_keyboard(),
            parse_mode=ParseMode.HTML,
        )
    else:
        await reply_message.reply_text(
            body,
            reply_markup=main_keyboard(),
            parse_mode=ParseMode.HTML,
        )


async def snapshot_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return

    if not authorized(update):
        await update.message.reply_text("ACCESS DENIED")
        return

    await run_device_snapshot(update.message)


async def send_usb_csv(query):
    await query.answer("Exporting CSV...")
    summary = await asyncio.to_thread(usb_monitor.export_csv)
    csv_path = usb_monitor.EXPORT_PATH

    if not csv_path.is_file() or csv_path.stat().st_size == 0:
        await safe_edit_message_text(
            query,
            f"<b>LOCKBOX / USB / EXPORT</b>\n\n<pre>{escape_html(summary)}</pre>",
            reply_markup=submenu_keyboard("usb"),
            parse_mode=ParseMode.HTML,
        )
        return

    size = csv_path.stat().st_size
    try:
        with csv_path.open("rb") as handle:
            await query.message.reply_document(
                document=handle,
                filename=csv_path.name,
                caption=f"USB Event Log ({format_size(size)})",
            )
    except Exception as error:
        logger.exception("Failed to send USB CSV")
        summary += f"\n\nUnable to send document: {error}"

    await safe_edit_message_text(
        query,
        f"<b>LOCKBOX / USB / EXPORT</b>\n\n<pre>{escape_html(summary)}</pre>",
        reply_markup=submenu_keyboard("usb"),
        parse_mode=ParseMode.HTML,
    )


async def terminal_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return

    if not authorized(update):
        await update.message.reply_text("ACCESS DENIED")
        return

    await update.message.reply_text(
        "TERMINAL READY\n\nSend a Linux command directly in this chat."
    )


async def terminal(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return

    if not authorized(update):
        await update.message.reply_text("ACCESS DENIED")
        return

    command = update.message.text.strip()

    if not command:
        return

    await update.message.reply_text(
        f"<pre>$ {truncate_escaped_html(command, TELEGRAM_MAX_LEN - 20)}</pre>",
        parse_mode=ParseMode.HTML,
    )

    result = await execute_command(command)
    await send_output(update, result)


# --------------------------------------------------
# POWER MANAGEMENT
# --------------------------------------------------

async def perform_power_action(query, action):
    await query.answer()

    if action == "reboot":
        command = ["/usr/bin/sudo", "-n", "/sbin/reboot"]
        label = "REBOOT"

    elif action == "shutdown":
        command = ["/usr/bin/sudo", "-n", "/sbin/poweroff"]
        label = "SHUTDOWN"

    else:
        return

    try:
        process = await asyncio.create_subprocess_exec(
            *command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=True,
        )

        try:
            _, stderr = await asyncio.wait_for(process.communicate(), timeout=5)
        except asyncio.TimeoutError:
            stderr = b""

        if process.returncode not in (None, 0):
            err_text = stderr.decode("utf-8", errors="replace").strip()
            logger.error("Power action %s failed (rc=%s): %s", label, process.returncode, err_text)
            await query.edit_message_text(
                f"Unable to submit {label} command.\n\n"
                f"{err_text or 'Check sudo permissions on the Raspberry Pi.'}",
                reply_markup=main_keyboard(),
            )
            return

        await query.edit_message_text(
            f"LOCKBOX {label} COMMAND SUBMITTED.\n\n"
            "The Raspberry Pi should now begin shutting down or restarting."
        )

    except Exception:
        logger.exception("Power action failed")

        await query.edit_message_text(
            f"Unable to submit {label} command.\n\n"
            "Check sudo permissions on the Raspberry Pi.",
            reply_markup=main_keyboard(),
        )


# --------------------------------------------------
# CALLBACK HANDLER
# --------------------------------------------------

async def button_handler(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    query = update.callback_query

    if not authorized(update):
        await query.answer("ACCESS DENIED", show_alert=True)
        return

    data = query.data or ""

    if data == "home":
        await query.answer()
        await show_menu(query, "main")
        return

    if data == "commands":
        await query.answer()
        await show_command_reference(query)
        return

    if data.startswith("cmdref:"):
        section = data.split(":", 1)[1]
        await query.answer()
        await show_command_reference(query, section)
        return

    if data.startswith("menu:"):
        section = data.split(":", 1)[1]

        if section not in MENU_TEXT:
            await query.answer("Unknown menu", show_alert=True)
            return

        await query.answer()
        await show_menu(query, section)
        return

    if data == "terminal":
        await query.answer()
        await safe_edit_message_text(
            query,
            "TERMINAL READY\n\n"
            "Send any Linux command directly in this chat.\n\n"
            "Example:\n"
            "<code>hostname -I</code>\n"
            "<code>df -h</code>\n"
            "<code>systemctl status apache2</code>",
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup([
                [
                    InlineKeyboardButton("HOME", callback_data="home"),
                ],
            ]),
        )
        return

    if data == "send:usb_csv":
        await send_usb_csv(query)
        return

    if data == "action:snapshot":
        await run_device_snapshot(query.message, query=query)
        return

    if data.startswith("run:"):
        parts = data.split(":")

        if len(parts) != 3:
            await query.answer("Invalid action", show_alert=True)
            return

        _, section, action = parts
        await show_result(query, section, action)
        return

    if data.startswith("confirm:"):
        action = data.split(":", 1)[1]

        if action not in ("reboot", "shutdown"):
            await query.answer("Invalid action", show_alert=True)
            return

        await query.answer()

        await safe_edit_message_text(
            query,
            f"CONFIRM {action.upper()}?\n\n"
            "This will interrupt anything currently running on the Pi.",
            reply_markup=power_confirmation_keyboard(action),
        )
        return

    if data.startswith("power:"):
        parts = data.split(":")

        if len(parts) != 3 or parts[2] != "yes":
            await query.answer("Invalid action", show_alert=True)
            return

        await perform_power_action(query, parts[1])
        return

    await query.answer("Unknown button", show_alert=True)


# --------------------------------------------------
# ERROR HANDLER
# --------------------------------------------------

async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    err = context.error
    if isinstance(err, (NetworkError, TimedOut)):
        logger.warning("Transient Telegram network error: %s", err)
        return

    logger.error("Unhandled exception in bot handler", exc_info=err)


# --------------------------------------------------
# STARTUP
# --------------------------------------------------

def main():
    if not BOT_TOKEN:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is missing.")

    if not OWNER_ID:
        raise RuntimeError("TELEGRAM_OWNER_ID is missing.")

    app = (
        Application.builder()
        .token(BOT_TOKEN)
        .post_init(usb_monitor.post_init)
        .post_shutdown(usb_monitor.post_shutdown)
        .build()
    )

    non_edited = ~filters.UpdateType.EDITED_MESSAGE

    app.add_handler(CommandHandler("start", start, filters=non_edited))
    app.add_handler(CommandHandler("id", get_id, filters=non_edited))
    app.add_handler(CommandHandler("help", help_command, filters=non_edited))
    app.add_handler(CommandHandler("terminal", terminal_command, filters=non_edited))
    app.add_handler(CommandHandler("pull", pull_command, filters=non_edited))
    app.add_handler(CommandHandler("inbox", inbox_command, filters=non_edited))
    app.add_handler(CommandHandler("snapshot", snapshot_command, filters=non_edited))

    app.add_handler(CallbackQueryHandler(button_handler))

    app.add_handler(
        MessageHandler(
            filters.Document.ALL & non_edited,
            handle_upload,
        )
    )

    app.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND & non_edited,
            terminal,
        )
    )

    app.add_error_handler(error_handler)

    logger.info("LOCKBOX PI TELEGRAM BOT STARTING")

    app.run_polling()


if __name__ == "__main__":
    main()
