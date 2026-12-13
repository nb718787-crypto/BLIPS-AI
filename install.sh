#!/usr/bin/env bash
set -e

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="$HOME/.local/bin"
mkdir -p "$BIN_DIR"

cat << EOS > "$BIN_DIR/Blips"
#!/usr/bin/env bash
if [ -f "$REPO_DIR/venv/bin/python3" ]; then
    exec "$REPO_DIR/venv/bin/python3" "$REPO_DIR/ai_vision_bridge.py" "\$@"
else
    exec python3 "$REPO_DIR/ai_vision_bridge.py" "\$@"
fi
EOS

chmod +x "$BIN_DIR/Blips"
ln -sf "$BIN_DIR/Blips" "$BIN_DIR/blips"

if [[ ":$PATH:" != *":$BIN_DIR:"* ]]; then
    echo 'export PATH="$HOME/.local/bin:$PATH"' >> "$HOME/.bashrc"
    echo "[+] Added $BIN_DIR to PATH in ~/.bashrc (run: source ~/.bashrc)"
fi

echo "[+] Installed! Start Blips from any folder by typing: Blips"
