# BLIPS-AI

**BLIPS-AI** is an open-source desktop AI hardware companion pairing an **ESP32-S3** and **1.3" SH1106 OLED display** with a Python host bridge. It renders expressive animated eyes over serial while connecting **Google Gemini** vision and audio understanding with neural voice synthesis (`edge-tts`).

No ESP32 on hand? Blips automatically detects if hardware is missing and launches a **Virtual Desktop OLED** simulator window so you can run the full AI companion on your computer immediately.

---

## Features
- **One-Word Terminal Launcher (`Blips`):** Includes `install.sh` so you can launch Blips from any folder simply by typing `Blips` (or `blips`).
- **First-Run API Key Setup:** Accepts all valid Google AI Studio keys (`AIza...` and `AQ....`) on first launch and saves your key locally in `~/.blips_key` (outside the repository folder).
- **Auto-ESP32 Detection & Virtual OLED Fallback:** Scans USB serial ports (`ttyACM*`, `ttyUSB*`, `COM*`) at startup. Streams `MOOD:x,y` commands to hardware if found, or opens a desktop OLED window automatically if unplugged.
- **Multimodal Vision & Voice:** Captures webcam snapshots and microphone audio and sends both to Gemini for contextual, expressive responses.
- **Neural Voice Output:** Speaks responses using `en-US-ChristopherNeural` via `edge-tts` (with automatic `espeak-ng` offline fallback).

---

## Quick Start

1. **Clone the repository and install Python packages:**
```bash
git clone https://github.com/nb718787-crypto/BLIPS-AI.git
cd BLIPS-AI
pip install -r requirements.txt
```

2. **Install the `Blips` terminal shortcut:**
```bash
bash install.sh
source ~/.bashrc
```

3. **Launch Blips from anywhere:**
```bash
Blips
```
On your first launch, the `BLIPS` banner appears followed immediately by:
```text
[!] No Gemini API key configured yet.
    Get a free key at: https://aistudio.google.com/apikey
Enter your Google AI Studio API key:
```
Paste any valid Gemini API key (`AIza...` or `AQ....`) and press **Enter**. Blips saves it locally to `~/.blips_key` so you will not be asked again on future runs.

---

## Ubuntu / Debian / MX Linux Special Cases

1. **`error: externally-managed-environment` when running `pip install`:**
   Use a virtual environment inside the `BLIPS-AI` folder before running `install.sh` (the `Blips` launcher detects `venv/` automatically):
```bash
sudo apt update && sudo apt install -y python3-venv
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
bash install.sh
```

2. **Missing system audio or OpenCV GUI libraries:**
```bash
sudo apt install -y mpg123 libportaudio2 libgl1
```

3. **ESP32-S3 Serial Port Permission Denied (`/dev/ttyACM0` or `/dev/ttyUSB0`):**
```bash
sudo usermod -aG dialout $USER
sudo apt remove brltty   # Optional: fixes Ubuntu braille service claiming USB-serial ports
```

---

## Hardware Wiring (Optional)
Flash `eyes.cpp` to an **ESP32-S3** (with `Adafruit GFX` and `Adafruit SH110X` libraries) and wire a **128x64 SH1106 I2C OLED** (`0x3C`):

| OLED Pin | ESP32-S3 Pin |
| :--- | :--- |
| **VCC** | `3.3V` |
| **GND** | `GND` |
| **SDA** | `GPIO 8` |
| **SCL** | `GPIO 9` |

---

## Interactive Controls

| Key | Mode | Description |
| :--- | :--- | :--- |
| **`ENTER`** | Vision + Mic | Records 4 seconds of voice + captures a webcam frame |
| **`v`** | Vision Only | Captures a webcam frame and comments on what it sees |
| **`h`** | Hands-Free | Listens continuously and triggers automatically when you speak |
| **`w`** | Auto-Watch | Periodically observes through the camera every 6 seconds |
| **`t`** | Text Chat | Type messages directly in the terminal (no mic/camera needed) |
