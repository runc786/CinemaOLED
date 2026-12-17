# CinemaOLED Player

**Dolby Vision & HDR10+ Dynamic Tone-Mapped Media Player for Windows**  
*Built for Samsung QD-OLED / Neo QLED TVs and HDR10+ displays that lack native Dolby Vision licensing.*

[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](https://www.gnu.org/licenses/gpl-3.0)
[![Platform: Windows 10/11](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6.svg)](#installation)
[![Buy Me A Coffee](https://img.shields.io/badge/Buy%20Me%20A%20Coffee-Support%20Development-FFDD00?logo=buy-me-a-coffee&logoColor=black)](https://www.buymeacoffee.com/aruncharak)

---

## What It Does

* **Dolby Vision & HDR10+ Dynamic Tone Mapping:** Uses `libmpv` (`vo=gpu-next` + `libplacebo`) with **SMPTE ST2094-40** dynamic tone mapping to map highlights directly to your display's peak luminance (default **1050 nits** for Samsung S90D QD-OLED).
* **3-Second TV-Style Format Banner:** Automatically displays a top-right badge (`DOLBY VISION PLAYING`, `HDR10+ PLAYING`, `HDR10 PLAYING`, `HLG HDR PLAYING`, or `SDR · BT.709 PLAYING`) when playback starts.
* **Automatic SDR / HDR Swapchain Switching:** Keeps standard BT.709 SDR movies in accurate SDR and switches to HDR output only for HDR10/HDR10+/Dolby Vision streams.
* **Live AI & Shader Upscaling (720p / 1080p → 4K):** Switch between **EWA Lanczos Sharp**, **FSRCNNX**, **AMD FSR 1 Spatial**, and **NVIDIA RTX VSR** live.
* **Floating Zero-Reflow HUD & Player Engine Drawer:** Controls and settings float over the video without shifting or resizing the frame.
* **VLC-Style Aspect Ratio (`A`) & Black-Bar Crop (`C`):** Instant keyboard and menu presets (`16:9`, `21:9`, `2.35:1`, `2.39:1`, `4:3`, `1:1`).
* **One-Click Audio Modes:** Switch between **Soundbar Bitstream** and **Earbuds / Stereo Downmix**.
* **Stremio & External Streaming Support:** Works directly as an external player for **Stremio Desktop** (via M3U playlist or direct stream URL from clipboard)—see the setup guide below.

---

## Installation (Windows 10 / 11 x64)

1. Download **`Setup_CinemaOLED.exe`** from the [**Releases**](../../releases) page.
2. Run the installer and launch **CinemaOLED Player**.

---

## Using with Stremio & External Streaming Apps

### Method 1: M3U Playlist (Recommended)
1. Open **Stremio** → **Settings** → **Player** → **Play in external player** → **M3U Playlist**.
2. Open **Windows Settings** → **Apps** → **Default apps**, search for **`.m3u`**, and select **`C:\Program Files\CinemaOLED\CinemaOLED.exe`**.

### Method 2: Direct URL / Clipboard Launch
1. Copy the stream link in Stremio.
2. Right-click inside **CinemaOLED** and select **Open → Open URL from Clipboard**.

---

## Keyboard Shortcuts

| Key | Action |
| :--- | :--- |
| **`Space`** | Play / Pause |
| **`F`** | Toggle Fullscreen |
| **`A`** | Cycle Aspect Ratio |
| **`C`** | Cycle Black-Bar Crop |
| **`I`** | Cycle HDR Telemetry HUD |
| **`B`** | Toggle Deband Filter |
| **`M`** | Mute / Unmute |
| **`S`** | Save PNG Screenshot (`Pictures\CinemaOLED`) |
| **`Left` / `Right`** | Seek -10s / +10s |

---

## Support the Project

[![Buy Me A Coffee](https://img.shields.io/badge/Buy%20Me%20A%20Coffee-Support%20Arun%20Charak-FFDD00?style=for-the-badge&logo=buy-me-a-coffee&logoColor=black)](https://www.buymeacoffee.com/aruncharak)

---

## Credits & Third-Party Licenses

Developed by **Arun Charak** ([github.com/runc786](https://github.com/runc786)). See [`THIRD_PARTY_LICENSES.txt`](THIRD_PARTY_LICENSES.txt) for attributions and license texts.

