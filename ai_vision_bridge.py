import os, sys, time, json, struct, math, random, threading, subprocess, wave, tempfile
from collections import deque
import cv2
import numpy as np
import serial
from serial.tools import list_ports
import sounddevice as sd
from google import genai
from google.genai import types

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
    while True:
        try:
            entered = input("Enter your Google AI Studio API key: ").strip()
        except (KeyboardInterrupt, EOFError):
            print("\nSetup cancelled.")
            os._exit(0)
        if entered:
            with open(key_file, "w", encoding="utf-8") as kf:
                kf.write(entered + "\n")
            try:
                os.chmod(key_file, 0o600)
            except Exception:
                pass
            print(f"Saved key locally to {key_file}\n")
            return entered


print_banner()
API_KEY = get_api_key()
client = genai.Client(api_key=API_KEY)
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

    print("Sending to Google AI Studio..." if text_prompt else "Sending frame to Google AI Studio...")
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
    print("Google AI Studio Bridge Online! (Auto-ESP32 Scanner + Virtual OLED Ready)")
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
