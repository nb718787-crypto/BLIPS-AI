# BLIPS-AI

**BLIPS-AI** is an open-source desktop AI hardware companion pairing an **ESP32-S3** and **1.3" SH1106 OLED display** with a Python host bridge. It renders expressive animated eyes over serial while connecting **Google Gemini** (with automatic local **Ollama** offline fallback) and neural voice synthesis (`edge-tts` + `espeak-ng`).

No ESP32 on hand? Blips automatically detects if hardware is missing and launches a **Virtual Desktop OLED** simulator window so you can run the full AI companion on your computer immediately.

---

## Features
- **One-Word Terminal Launcher (`Blips`):** Includes `install.sh` so you can launch Blips from any folder simply by typing `Blips` (or `blips`).
- **Online + Offline Hybrid Brain:** Uses Google Gemini (`AIza...` and `AQ....` keys) when online, and automatically falls back to a local **Ollama** model (`llama3.2:3b` / `llava` / `moondream`) if internet drops or if launched in offline mode.
- **Auto-ESP32 Detection & Virtual OLED Fallback:** Scans USB serial ports (`ttyACM*`, `ttyUSB*`, `COM*`) at startup. Streams `MOOD:x,y` commands to hardware if found, or opens a desktop OLED window automatically if unplugged.
- **Multimodal Vision & Voice:** Captures webcam snapshots and microphone audio and sends both to Gemini for contextual, expressive responses.
- **Neural + Offline Voice Output:** Speaks responses using `en-US-ChristopherNeural` via `edge-tts` with automatic `espeak-ng` offline speech fallback.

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
    Or type 'offline' (or press Enter) to run locally with Ollama.
Enter Google AI Studio API key [or 'offline']:
```
Paste any valid Gemini API key (`AIza...` or `AQ....`), or type `offline` to run locally without an API key. Your choice is saved in `~/.blips_key`.

---

## Offline Mode (Local Ollama)

Don't have a local AI installed yet? If you launch Blips in offline mode without Ollama installed, it safely alerts you instead of crashing—just run the setup commands below. **Once installed, `ai_vision_bridge.py` connects to Ollama (`http://127.0.0.1:11434`) and selects your local model automatically with zero configuration:**

1. **Install Ollama and pull a local model:**
```bash
curl -fsSL https://ollama.com/install.sh | sh
# If your Linux distro doesn't auto-start services, start Ollama first:
# nohup ollama serve >/tmp/ollama.log 2>&1 &
ollama pull llama3.2:3b
# Optional: pull a local vision model for offline camera mode ('v')
ollama pull moondream
```

2. **Force offline mode on any launch:**
```bash
BLIPS_OFFLINE=1 Blips
```

**What's New in Offline Mode:**
- **Dedicated Offline Home Panel:** Launching in offline mode displays a streamlined menu with **`t`** (Text Chat) and **`m`** (Switch Model) instead of online microphone options.
- **One-Key Model Switching (`m`):** Toggle directly between **`llama3.2:3b`** (fast text chat) and **`moondream`** (local webcam vision, unlocking **`v`** for Vision Only).
- *(Microphone audio modes `ENTER` and `h` remain online-only.)*
*(Note: Microphone audio recording requires online Gemini; in offline mode, use **`t`** for Text Chat or **`v`** for Vision Only.)*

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

2. **Missing system audio, offline speech, or OpenCV GUI libraries:**
```bash
sudo apt install -y mpg123 espeak-ng libportaudio2 libgl1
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
| **`ENTER`** | Vision + Mic | Records 4 seconds of voice + captures a webcam frame (Online) |
| **`v`** | Vision Only | Captures a webcam frame and comments on what it sees |
| **`h`** | Hands-Free | Listens continuously and triggers automatically when you speak |
| **`w`** | Auto-Watch | Periodically observes through the camera every 6 seconds |
| **`t`** | Text Chat | Type messages directly in the terminal (Online & Offline) |
