# Telegram Control Center Bot for Raspberry Pi 

A Raspberry Pi-based system management platform featuring a Telegram control bot

<img width="1325" height="888" alt="Screenshot 2026-12-31 at 21 05 00" src="https://github.com/user-attachments/assets/2dd9e258-ae44-4e81-8571-7b7dff70e78f" />

## System Information

| Component | Specification |
|---|---|
| OS | Debian GNU/Linux 13 (Trixie) ARM64 |
| Hardware | Raspberry Pi 4 Model B Rev 1.5 |
| Kernel | 6.18.65+rpt-rpi-v8 |
| Web Server | Apache |
| Shell | Bash 5.2.37 |
| CPU | Quad-core @ 1.8 GHz |
| Memory | 1.8 GB RAM |
| Display | 480 × 320 |
| Packages | 2,450 (dpkg) |

## Features

- **Telegram Control Center** — Remote Raspberry Pi management.
- **Web Dashboard** — Lockbox system control interface.
- **USB Monitoring** — Device detection and event monitoring.
- **System Snapshots** — System information and status reporting.
- **Command Reference** — Built-in system command documentation.


## Project Structure

```
lockboxpi/
├── telegram/
│   ├── telbot.py
│   ├── snapshot.py
│   └── usb_monitor.py
├── website/
│   ├── index.html
│   ├── commands.html
│   └── frp.html
├── .env.example
├── .gitignore
└── README.md


```

## ENV

```


TELEGRAM_BOT_TOKEN=
TELEGRAM_CHAT_ID=

# Optional 

LOCKBOX_HOSTNAME=lockboxpi
LOCKBOX_LOG_LEVEL=INFO

```

