import base64
import io
import json
import urllib.request
from types import SimpleNamespace
import os, sys, time, json, struct, math, random, threading, subprocess, wave, tempfile
from collections import deque
import cv2
import numpy as np
import serial
from serial.tools import list_ports
import sounddevice as sd
from google import genai
from google.genai import types



import signal as _sig, sys as _sys

_BLIPS_OFFLINE_CHOICE = "llama"

def _is_offline_mode():
    import os as _os
    return (
        _os.environ.get("BLIPS_OFFLINE") == "1"
        or str(globals().get("API_KEY", "")).strip().upper() == "OFFLINE"
    )

def _installed_ollama_models():
    import json as _json, urllib.request as _req
    try:
        with _req.urlopen("http://127.0.0.1:11434/api/tags", timeout=2) as resp:
            data = _json.loads(resp.read().decode("utf-8"))
        return [m.get("name", "") for m in data.get("models", []) if m.get("name")]
    except Exception:
        return []

def _resolve_offline_model(default_model):
    installed = _installed_ollama_models()
    target = "moondream" if _BLIPS_OFFLINE_CHOICE == "moondream" else "llama"
    for name in installed:
        if target in name.lower():
            return name
    return default_model

def _install_offline_home_menu():
    import builtins as _bi
    _orig_input = _bi.input
    if getattr(_orig_input, "_blips_menu_patched", False):
        return

    def _wrapped_input(prompt=""):
        if _is_offline_mode() and "Vision + Mic" in str(prompt) and "[t] = Text chat" in str(prompt):
            global _BLIPS_OFFLINE_CHOICE
            while True:
                active_label = _resolve_offline_model(
                    "moondream" if _BLIPS_OFFLINE_CHOICE == "moondream" else "llama3.2:3b"
                )
                choice = _orig_input(
                    f"\n[t] = Text chat | [m] = Switch model (Active: {active_label} | llama / moondream): "
                ).strip().lower()
                if choice == "t":
                    return "t"
                if choice == "m":
                    installed = _installed_ollama_models()
                    if _BLIPS_OFFLINE_CHOICE == "llama":
                        if any("moondream" in m.lower() for m in installed):
                            _BLIPS_OFFLINE_CHOICE = "moondream"
                            print(f"Switched offline model to: {_resolve_offline_model('moondream')}")
                        else:
                            print("moondream is not installed yet. Run 'ollama pull moondream' first (staying on llama).")
                    else:
                        _BLIPS_OFFLINE_CHOICE = "llama"
                        print(f"Switched offline model to: {_resolve_offline_model('llama3.2:3b')}")
                    continue
                if choice == "v" and _BLIPS_OFFLINE_CHOICE == "moondream":
                    return "v"
                print("Offline mode: press [t] for Text chat or [m] to switch between llama and moondream.")
        return _orig_input(prompt)

    _wrapped_input._blips_menu_patched = True
    _bi.input = _wrapped_input

_install_offline_home_menu()

def _clean_sigint(signum, frame):
    _sys.stdout.write("\n")
    _sys.stdout.flush()
    _sig.default_int_handler(signum, frame)
_sig.signal(_sig.SIGINT, _clean_sigint)

def _enable_v1beta_fallback():
    try:
        from google import genai as _g
        _orig_client = _g.Client
        if getattr(_orig_client, "_blips_patched", False):
            return

        def _wrapped_client(*args, **kwargs):
            kwargs.setdefault("http_options", {"api_version": "v1beta"})
            c = _orig_client(*args, **kwargs)
            _orig_gen = c.models.generate_content

            def _safe_gen(*g_args, **g_kwargs):
                try:
                    return _orig_gen(*g_args, **g_kwargs)
                except Exception as exc:
                    if "Developer instruction is not enabled" not in str(exc):
                        raise
                    cfg = g_kwargs.get("config")
                    sys_inst = getattr(cfg, "system_instruction", None) if cfg is not None else None
                    if not sys_inst:
                        raise
                    if isinstance(sys_inst, (list, tuple)):
                        sys_inst = "\n".join(str(x) for x in sys_inst)
                    try:
                        cfg.system_instruction = None
                    except Exception:
                        g_kwargs.pop("config", None)
                    contents = g_kwargs.get("contents")
                    prefix = f"Instructions:\n{sys_inst}\n\nUser input:"
                    if isinstance(contents, list):
                        g_kwargs["contents"] = [prefix] + contents
                    elif contents is not None:
                        g_kwargs["contents"] = [prefix, contents]
                    else:
                        g_kwargs["contents"] = prefix
                    return _orig_gen(*g_args, **g_kwargs)

            c.models.generate_content = _safe_gen
            return c

        _wrapped_client._blips_patched = True
        _g.Client = _wrapped_client
    except Exception:
        pass

_enable_v1beta_fallback()

API_KEY = os.environ.get("GEMINI_API_KEY") or "PASTE_YOUR_GEMINI_API_KEY_HERE"
MODEL_ID = "gemini-3.5-flash-lite"
BAUD_RATE = 115200
SAMPLE_RATE = 16000

# Known USB Vendor IDs for ESP32-S3 native USB and common USB-UART bridges
ESP32_VIDS = {
    0x303A,  # Espressif native USB (ESP32-S3 / C3 / C6 / S2)
    0x10C4,  # Silicon Labs CP210x
    0x1A86,  # WCH CH340 / CH341 / CH9102
    0x0403,  # FTDI
}

SYSTEM_PROMPT = """You are a tiny, expressive desktop robot living in an OLED screen on a maker's desk.
You are friendly, curious, and encouraging like a supportive lab partner, and concise (1 to 2 short punchy sentences max).
Never repeat a joke or comment you already made in recent turns.
Respond ONLY in valid JSON with keys:
- "mood": one of ["HAPPY", "THINKING", "SURPRISED", "ANGRY", "IDLE"]
- "look_x": integer from -10 (left) to 10 (right) toward what caught your attention
- "look_y": integer from -6 (up) to 6 (down)
- "reply": your spoken response"""


def find_and_connect_esp32(baud: int = BAUD_RATE):
    """Scan serial ports for an ESP32 / USB-UART board; return (Serial, port_name) or (None, None)."""
    candidates = []
    for p in list_ports.comports():
        desc = f"{p.description or ''} {p.manufacturer or ''} {p.hwid or ''}".lower()
        dev = (p.device or "").lower()
        is_esp = (
            (p.vid in ESP32_VIDS)
            or any(k in desc for k in ("esp32", "espressif", "cp210", "ch340", "ch910", "usb serial", "uart"))
            or any(k in dev for k in ("ttyacm", "ttyusb", "cu.usb"))
        )
        if is_esp:
            candidates.append(p.device)

    for port in candidates:
        try:
            s = serial.Serial()
            s.port = port
            s.baudrate = baud
            s.dtr = False
            s.rts = False
            s.open()
            time.sleep(1.5)
            return s, port
        except Exception:
            continue
    return None, None


class VirtualOLED:
    """Compact desktop OLED simulator (128x64 scaled 3x) when no ESP32 hardware is connected."""

    def __init__(self):
        self.lock = threading.Lock()
        self.mood = "IDLE"
        self.target_x = 0.0
        self.target_y = 0.0
        self.cur_x = 0.0
        self.cur_y = 0.0
        self.eye_open = 1.0
        self.target_open = 1.0
        self.last_blink = time.time()
        self.next_blink_delay = random.uniform(2.2, 5.0)
        self.last_idle_move = time.time()

    def set_face(self, mood: str, x: int = 0, y: int = 0):
        with self.lock:
            self.mood = mood.upper()
            self.target_x = float(max(-12, min(12, x)))
            self.target_y = float(max(-8, min(8, y)))

    def _draw_rounded_rect(self, img, x, y, w, h, r, color):
        r = max(1, min(r, w // 2, h // 2))
        cv2.rectangle(img, (x + r, y), (x + w - r, y + h), color, -1)
        cv2.rectangle(img, (x, y + r), (x + w, y + h - r), color, -1)
        for cx, cy in ((x + r, y + r), (x + w - r, y + r), (x + r, y + h - r), (x + w - r, y + h - r)):
            cv2.circle(img, (cx, cy), r, color, -1)

    def _draw_eye(self, canvas, center_x: int, center_y: int, w: int, h: int, is_left: bool, mood: str):
        cur_h = max(2, int(h * self.eye_open))
        top_y = center_y - cur_h // 2
        left_x = center_x - w // 2
        radius = min(8, cur_h // 2)
        white = (255, 245, 220)  # Crisp SH1106 ice-white tint
        black = (10, 10, 14)

        self._draw_rounded_rect(canvas, left_x, top_y, w, cur_h, radius, white)

        if self.eye_open > 0.45:
            if mood == "HAPPY":
                cv2.circle(canvas, (center_x, int(center_y + h * 0.72)), int(w * 0.62), black, -1)
            elif mood == "ANGRY":
                if is_left:
                    pts = np.array([[left_x - 2, top_y - 2], [left_x + w + 2, top_y - 2], [left_x + w + 2, top_y + 12]], np.int32)
                else:
                    pts = np.array([[left_x - 2, top_y - 2], [left_x + w + 2, top_y - 2], [left_x - 2, top_y + 12]], np.int32)
                cv2.fillPoly(canvas, [pts], black)
            elif mood == "SURPRISED":
                cv2.circle(canvas, (center_x, center_y), 5, black, -1)

    def render_frame(self):
        now = time.time()
        with self.lock:
            mood = self.mood
            if now - self.last_blink > self.next_blink_delay:
                self.target_open = 0.0
                if self.eye_open < 0.14:
                    self.target_open = 1.0
                    self.last_blink = now
                    self.next_blink_delay = random.uniform(2.2, 5.2)

            if mood == "IDLE" and now - self.last_idle_move > random.uniform(1.4, 2.8):
                self.target_x = random.uniform(-6, 6)
                self.target_y = random.uniform(-3, 3)
                self.last_idle_move = now

            self.cur_x += (self.target_x - self.cur_x) * 0.22
            self.cur_y += (self.target_y - self.cur_y) * 0.22
            self.eye_open += (self.target_open - self.eye_open) * 0.45

            cx_off = int(self.cur_x)
            cy_off = int(self.cur_y)

        if mood == "SPEAKING":
            cy_off += int(math.sin(now * 20.0) * 2.0)

        eye_w = 34 if mood == "SURPRISED" else 32
        eye_h = 43 if mood in ("SURPRISED", "LISTENING") else (30 if mood == "THINKING" else 38)

        oled = np.full((64, 128, 3), (10, 10, 14), dtype=np.uint8)
        self._draw_eye(oled, 40 + cx_off, 32 + cy_off, eye_w, eye_h, True, mood)
        self._draw_eye(oled, 88 + cx_off, 32 + cy_off, eye_w, eye_h, False, mood)

        if mood == "LISTENING":
            pulse = 2 + int((math.sin(now * 8.0) + 1.0) * 1.5)
            cv2.circle(oled, (120, 8), pulse, (255, 220, 100), -1)

        scaled = cv2.resize(oled, (384, 192), interpolation=cv2.INTER_NEAREST)
        bar = np.full((28, 384, 3), (22, 24, 30), dtype=np.uint8)
        cv2.putText(
            bar,
            f"BLIPS VIRTUAL OLED | {mood}",
            (10, 19),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.48,
            (180, 220, 255),
            1,
            cv2.LINE_AA,
        )
        return np.vstack([scaled, bar])

    def spin(self, stop_event: threading.Event):
        win_name = "BLIPS - Virtual OLED"
        try:
            cv2.namedWindow(win_name, cv2.WINDOW_AUTOSIZE | cv2.WINDOW_GUI_NORMAL)
        except Exception as e:
            print(f"Display unavailable ({e}); continuing in terminal-only mode.")
            while not stop_event.is_set():
                time.sleep(0.2)
            return

        while not stop_event.is_set():
            frame = self.render_frame()
            cv2.imshow(win_name, frame)
            key = cv2.waitKey(16) & 0xFF
            if key in (27, ord("q")):
                stop_event.set()
                break
        cv2.destroyAllWindows()


def print_banner():
    lines = [
        "\033[38;5;51m    ____  __    ________  _____\033[0m",
        "\033[38;5;45m   / __ )/ /   /  _/ __ \\/ ___/\033[0m",
        "\033[38;5;39m  / __  / /    / // /_/ /\\__ \\ \033[0m",
        "\033[38;5;99m / /_/ / /____/ // ____/___/ / \033[0m",
        "\033[38;5;135m/_____/_____/___/_/    /____/  \033[0m",
    ]
    print("\n" + "\n".join(lines))
    print("\033[38;5;245m  ESP32-S3 OLED & AI Hardware Companion\033[0m")
    print("\033[38;5;39m  https://github.com/nb718787-crypto/BLIPS-AI\033[0m\n")


def get_api_key() -> str:
    if os.environ.get("BLIPS_OFFLINE", "").strip().lower() in ("1", "true", "yes"):
        return "OFFLINE"
    key_file = os.path.expanduser("~/.blips_key")
    env_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if env_key:
        return env_key
    if API_KEY and API_KEY != "PASTE_YOUR_GEMINI_API_KEY_HERE":
        return API_KEY.strip()
    if os.path.exists(key_file):
        saved = open(key_file, "r", encoding="utf-8").read().strip()
        if saved:
            return saved
    print("[!] No Gemini API key configured yet.")
    print("    Get a free key at: https://aistudio.google.com/apikey")
    print("    Or type 'offline' (or press Enter) to run locally with Ollama.")
    while True:
        try:
            entered = input("Enter Google AI Studio API key [or 'offline']: ").strip()
        except (KeyboardInterrupt, EOFError):
            print("\nSetup cancelled.")
            os._exit(0)
        if not entered or entered.lower() == "offline":
            with open(key_file, "w", encoding="utf-8") as kf:
                kf.write("OFFLINE\n")
            print("[+] Offline mode saved (using local Ollama).\n")
            return "OFFLINE"
        with open(key_file, "w", encoding="utf-8") as kf:
            kf.write(entered + "\n")
        try:
            os.chmod(key_file, 0o600)
        except Exception:
            pass
        print(f"Saved key locally to {key_file}\n")
        return entered


class _HybridModels:
    def __init__(self, gemini_client):
        self._gemini = gemini_client

    def _json_envelope(self, reply_text: str, mood="HAPPY", x=0, y=0) -> str:
        if isinstance(mood, (list, tuple)):
            if len(mood) >= 2:
                x, y = mood[0], mood[1]
            mood = "HAPPY"
        mood_str = str(mood or "HAPPY").strip().upper()
        if mood_str not in ("HAPPY", "IDLE", "THINKING", "SURPRISED", "ANGRY", "SAD"):
            mood_str = "HAPPY"
        try:
            xi, yi = int(x), int(y)
        except Exception:
            xi, yi = 0, 0
        return json.dumps({
            "mood": mood_str,
            "x": xi,
            "y": yi,
            "reply": reply_text,
            "response": reply_text,
            "text": reply_text,
            "speech": reply_text,
        })

    def _get_ollama_models(self):
        req = urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=2)
        data = json.loads(req.read().decode("utf-8"))
        return [m.get("name", "") for m in data.get("models", []) if m.get("name")]

    def _pick_ollama_model(self, names, has_images: bool) -> str:
        env_model = os.environ.get("OLLAMA_MODEL", "").strip()
        if env_model:
            return env_model
        if has_images:
            for v in ("llava", "moondream", "llama3.2-vision", "minicpm-v"):
                for n in names:
                    if v in n.lower():
                        return n
        for preferred in ("llama3.2:3b", "llama3.2", "llama3.1", "mistral", "gemma2", "qwen2.5"):
            for n in names:
                if preferred in n.lower():
                    return n
        return names[0]

    def _extract_contents(self, contents):
        texts = []
        images_b64 = []
        has_audio = False
        items = contents if isinstance(contents, (list, tuple)) else [contents]
        for item in items:
            if item is None:
                continue
            if isinstance(item, str):
                texts.append(item)
                continue
            if hasattr(item, "save") and hasattr(item, "mode"):
                buf = io.BytesIO()
                item.save(buf, format="JPEG")
                images_b64.append(base64.b64encode(buf.getvalue()).decode("ascii"))
                continue
            inline = getattr(item, "inline_data", None)
            if inline is not None:
                mime = getattr(inline, "mime_type", "") or ""
                raw = getattr(inline, "data", None)
                if raw:
                    b64_str = raw if isinstance(raw, str) else base64.b64encode(raw).decode("ascii")
                    if mime.startswith("image/"):
                        images_b64.append(b64_str)
                    elif mime.startswith("audio/"):
                        has_audio = True
                continue
            part_text = getattr(item, "text", None)
            if isinstance(part_text, str):
                texts.append(part_text)
                continue
            texts.append(str(item))
        return "\n".join(texts).strip(), images_b64, has_audio

    def _call_ollama(self, contents, config=None):
        prompt, images_b64, has_audio = self._extract_contents(contents)
        if has_audio and not prompt:
            return SimpleNamespace(
                text=self._json_envelope(
                    "I am in offline mode right now, so microphone audio is unavailable. Press t for text chat or v for camera vision."
                )
            )
        try:
            installed_models = self._get_ollama_models()
        except Exception:
            return SimpleNamespace(
                text=self._json_envelope(
                    "No local Ollama server was found. Install Ollama and run ollama pull llama3.2:3b to chat offline."
                )
            )
        if not installed_models:
            return SimpleNamespace(
                text=self._json_envelope(
                    "Ollama is running, but no model is installed yet. Run ollama pull llama3.2:3b in your terminal."
                )
            )
        if images_b64 and not prompt:
            prompt = "Describe what you see briefly and naturally."
        model_name = self._pick_ollama_model(installed_models, bool(images_b64))
        sys_inst = None
        if isinstance(config, dict):
            sys_inst = config.get("system_instruction")
        elif config is not None:
            sys_inst = getattr(config, "system_instruction", None)
        if not sys_inst:
            for gname in ("SYSTEM_INSTRUCTION", "SYSTEM_PROMPT", "BLIPS_PROMPT", "PERSONA"):
                val = globals().get(gname)
                if isinstance(val, str) and val.strip():
                    sys_inst = val.strip()
                    break
        if isinstance(sys_inst, (list, tuple)):
            sys_inst = "\n".join(str(x) for x in sys_inst)
        if not sys_inst:
            sys_inst = (
                "You are Blips, a witty, expressive desktop AI hardware companion living on an ESP32-S3 with an animated OLED face. "
                "Your name is Blips. Keep replies short, punchy, and full of personality."
            )
        json_rule = (
            'Respond ONLY with valid JSON: '
            '{"mood": "HAPPY", "x": 0, "y": 0, "reply": "your short spoken response"} '
            '(mood must be one of HAPPY, IDLE, THINKING, SURPRISED, ANGRY; x and y are eye gaze coordinates from -10 to 10).'
        )
        identity_lock = "STRICT IDENTITY RULE: Your name is ALWAYS Blips (never Nova or any other name). You are Blips, an ESP32-S3 OLED desktop AI companion."
        full_system = f"{identity_lock}\n{sys_inst}\n\n{json_rule}"

        payload = {
            "model": _resolve_offline_model(model_name),
            "prompt": prompt or "Hello!",
            "system": full_system,
            "format": "json",
            "stream": False,
        }
        if images_b64:
            payload["images"] = images_b64
        req = urllib.request.Request(
            "http://127.0.0.1:11434/api/generate",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                body = json.loads(resp.read().decode("utf-8"))
                raw_reply = (body.get("response") or "").strip()
                try:
                    parsed = json.loads(raw_reply)
                    reply_text = str(parsed.get("reply") or parsed.get("text") or parsed.get("response") or raw_reply)
                    mood = parsed.get("mood", "HAPPY")
                    x = parsed.get("x", 0)
                    y = parsed.get("y", 0)
                except Exception:
                    reply_text = raw_reply or "My local model returned an empty response."
                    mood, x, y = "HAPPY", 0, 0
                return SimpleNamespace(text=self._json_envelope(reply_text, mood, x, y))
        except Exception as exc:
            return SimpleNamespace(
                text=self._json_envelope(f"Offline Ollama request failed: {exc}")
            )

    def generate_content(self, model=None, contents=None, config=None, **kwargs):
        if self._gemini is not None:
            try:
                return self._gemini.models.generate_content(
                    model=model, contents=contents, config=config, **kwargs
                )
            except Exception as exc:
                print(f"[Offline Fallback] Gemini unreachable ({exc.__class__.__name__}), switching to local Ollama...")
        else:
            print("[Offline Mode] Using local Ollama...")
        return self._call_ollama(contents, config=config)


class HybridAIClient:
    def __init__(self, api_key: str):
        if api_key and api_key.upper() != "OFFLINE":
            self._gemini = genai.Client(api_key=api_key)
        else:
            self._gemini = None
        self.models = _HybridModels(self._gemini)


print_banner()
API_KEY = get_api_key()
client = HybridAIClient(api_key=API_KEY)
memory = deque(maxlen=6)

ser, detected_port = find_and_connect_esp32(BAUD_RATE)
virtual_oled = None
if ser is not None:
    print(f"ESP32 detected on {detected_port}! Streaming face telemetry to hardware OLED.")
else:
    print("No ESP32 detected — launching Virtual Desktop OLED window!")
    virtual_oled = VirtualOLED()

cap = None
backend = cv2.CAP_V4L2 if sys.platform.startswith("linux") else cv2.CAP_ANY
for idx in range(5):
    c = cv2.VideoCapture(idx, backend)
    if c.isOpened():
        cap = c
        print(f"Webcam opened on camera index {idx}")
        break
if cap is not None:
    for _ in range(3):
        cap.read()
else:
    print("No webcam detected — vision modes will capture blank frames, text chat [t] still works.")


def send_face(mood: str, x: int = 0, y: int = 0):
    global ser
    if ser is not None:
        try:
            cmd = f"{mood.upper()}:{int(x)},{int(y)}\n"
            ser.write(cmd.encode())
        except Exception:
            print("ESP32 disconnected.")
            ser = None
    if virtual_oled is not None:
        virtual_oled.set_face(mood, x, y)


def grab_frame_bytes() -> bytes:
    if cap is None:
        return b""
    ret, frame = False, None
    for _ in range(2):
        ret, frame = cap.read()
    if not ret or frame is None:
        return b""
    ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
    return buf.tobytes() if ok else b""


def record_audio_bytes(seconds: float = 4.0) -> bytes:
    audio = sd.rec(int(seconds * SAMPLE_RATE), samplerate=SAMPLE_RATE, channels=1, dtype="int16")
    sd.wait()
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
        wav_path = f.name
    with wave.open(wav_path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(audio.tobytes())
    with open(wav_path, "rb") as rf:
        data = rf.read()
    os.remove(wav_path)
    return data


def wait_for_voice(stop_event: threading.Event, threshold: float = 550.0):
    print("Listening for your voice... (speak anytime, Ctrl+C for menu)")
    while not stop_event.is_set():
        chunk = sd.rec(int(0.35 * SAMPLE_RATE), samplerate=SAMPLE_RATE, channels=1, dtype="int16")
        sd.wait()
        samples = struct.unpack(f"<{len(chunk)}h", chunk.tobytes())
        rms = math.sqrt(sum(s * s for s in samples) / max(len(samples), 1))
        if rms > threshold:
            return


def speak(text: str, mood: str, lx: int, ly: int):
    send_face("SPEAKING", lx, ly)
    try:
        p1 = subprocess.Popen(
            ["python3", "-m", "edge_tts", "--voice", "en-US-ChristopherNeural", "--rate=+5%", "--pitch=-2Hz", "--text", text],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        p2 = subprocess.Popen(["mpg123", "-q", "-"], stdin=p1.stdout, stderr=subprocess.DEVNULL)
        p1.stdout.close()
        p2.wait()
    except Exception:
        subprocess.run(["espeak-ng", "-v", "en-us+m3", "-s", "145", "-p", "42", text])
    send_face(mood, lx, ly)


def interact(use_mic: bool = False, text_prompt: str = None):
    if text_prompt:
        audio_bytes = b""
        img_bytes = b""
        send_face("THINKING", -3, -2)
    else:
        send_face("LISTENING" if use_mic else "THINKING", 0, 2)
        audio_bytes = record_audio_bytes(4.0) if use_mic else b""
        send_face("THINKING", -3, -2)
        img_bytes = grab_frame_bytes()

    contents = []
    for past_user, past_bot in memory:
        contents.append(types.Content(role="user", parts=[types.Part.from_text(text=past_user)]))
        contents.append(types.Content(role="model", parts=[types.Part.from_text(text=past_bot)]))

    user_parts = []
    if text_prompt:
        user_parts.append(types.Part.from_text(text=text_prompt))
    else:
        if img_bytes:
            user_parts.append(types.Part.from_bytes(data=img_bytes, mime_type="image/jpeg"))
        if audio_bytes:
            user_parts.append(types.Part.from_bytes(data=audio_bytes, mime_type="audio/wav"))
            user_parts.append(types.Part.from_text(text="Listen to what I just said while looking through your camera, and reply."))
        else:
            user_parts.append(types.Part.from_text(text="Look through your camera and comment on what you see right now."))

    contents.append(types.Content(role="user", parts=user_parts))

    print(f"Sending to local Ollama..." if str(API_KEY).upper() == "OFFLINE" else "Sending to Google AI Studio..." if text_prompt else f"Sending frame to local Ollama..." if str(API_KEY).upper() == "OFFLINE" else "Sending frame to Google AI Studio...")
    resp = None
    for m_id in [MODEL_ID, "gemini-2.5-flash-lite", "gemini-2.5-flash"]:
        try:
            resp = client.models.generate_content(
                model=m_id,
                contents=contents,
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM_PROMPT,
                    response_mime_type="application/json",
                    temperature=0.85,
                ),
            )
            break
        except Exception as err:
            if "503" in str(err) or "UNAVAILABLE" in str(err) or "429" in str(err):
                print(f"{m_id} busy, switching model...")
                continue
            raise
    if resp is None:
        raise RuntimeError("All Gemini models temporarily busy.")

    raw = resp.text.strip()
    data = json.loads(raw)
    mood = data.get("mood", "HAPPY")
    lx = data.get("look_x", 0)
    ly = data.get("look_y", 0)
    reply = data.get("reply", "Interesting.")

    mem_tag = text_prompt if text_prompt else ("[Camera snapshot" + (" + user spoke]" if use_mic else "]"))
    memory.append((mem_tag, raw))
    print(f"[{mood} @ ({lx},{ly})] {reply}")
    speak(reply, mood, lx, ly)


def brain_loop(stop_event: threading.Event):
    print(f'{"Offline Local Ollama" if str(API_KEY).upper() == "OFFLINE" else "Google AI Studio"} Bridge Online! (Auto-ESP32 Scanner + Virtual OLED Ready)')
    send_face("IDLE", 0, 0)

    while not stop_event.is_set():
        try:
            mode = input("\n[ENTER] = Vision + Mic (4s) | [v] = Vision only | [h] = Hands-free voice | [w] = Auto-watch | [t] = Text chat: ").strip().lower()
            if mode == "t":
                print("Text chat mode (press Enter on empty line to exit to menu):")
                while not stop_event.is_set():
                    msg = input("You: ").strip()
                    if not msg:
                        break
                    interact(use_mic=False, text_prompt=msg)
            elif mode == "v":
                interact(use_mic=False)
            elif mode == "h":
                try:
                    while not stop_event.is_set():
                        send_face("IDLE", 0, 0)
                        wait_for_voice(stop_event)
                        if stop_event.is_set():
                            break
                        interact(use_mic=True)
                except KeyboardInterrupt:
                    print("\nExited hands-free mode.")
            elif mode == "w":
                try:
                    while not stop_event.is_set():
                        interact(use_mic=False)
                        time.sleep(6)
                except KeyboardInterrupt:
                    print("\nExited auto-watch loop.")
            else:
                interact(use_mic=True)
        except (EOFError, KeyboardInterrupt):
            stop_event.set()
            break
        except Exception as e:
            print(f"Error: {e}")


if __name__ == "__main__":
    stop_event = threading.Event()
    try:
        if virtual_oled is not None:
            worker = threading.Thread(target=brain_loop, args=(stop_event,), daemon=True)
            worker.start()
            virtual_oled.spin(stop_event)
        else:
            brain_loop(stop_event)
    except KeyboardInterrupt:
        print("\nShutting down cleanly...")
    finally:
        stop_event.set()
        send_face("IDLE", 0, 0)
        if cap is not None:
            cap.release()
        cv2.destroyAllWindows()
        if ser is not None:
            ser.close()
        os._exit(0)
