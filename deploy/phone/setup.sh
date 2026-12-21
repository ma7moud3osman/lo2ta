#!/data/data/com.termux/files/usr/bin/bash
# Lo2ta worker on an Android phone (Termux): reads the stores that block cloud servers
# (Amazon.eg, Amazon.com, Jumia) from the phone's own connection, with no browser.
#
# Run once in Termux:
#   curl -fsSL https://raw.githubusercontent.com/ma7moud3osman/lo2ta/main/deploy/phone/setup.sh | bash
# It needs the file lo2ta-phone.env (LO2TA_DB_URL and the phone worker's token) in the phone's
# Downloads folder; Termux asks once for storage access to read it.
#
# Debian runs inside Termux (proot-distro) because the project's packages have no Android builds.
set -euo pipefail

ENV_SRC="$HOME/storage/downloads/lo2ta-phone.env"

if [ ! -f "$ENV_SRC" ]; then
  [ -d "$HOME/storage" ] || termux-setup-storage
  sleep 3
fi
if [ ! -f "$ENV_SRC" ]; then
  echo "lo2ta-phone.env is not in Downloads. Put it there and run this again."
  exit 1
fi

pkg update -y
pkg install -y proot-distro
proot-distro list 2>/dev/null | grep -q "debian.*installed" || proot-distro install debian || true

mkdir -p "$HOME/lo2ta-phone"
cp "$ENV_SRC" "$HOME/lo2ta-phone/.env"
chmod 600 "$HOME/lo2ta-phone/.env"

proot-distro login debian --termux-home -- bash -c '
  set -e
  export DEBIAN_FRONTEND=noninteractive
  command -v git >/dev/null || { apt-get update -q && apt-get install -y -q git curl ca-certificates; }
  [ -x "$HOME/.local/bin/uv" ] || curl -LsSf https://astral.sh/uv/install.sh | sh
  [ -d "$HOME/lo2ta/.git" ] || git clone -q https://github.com/ma7moud3osman/lo2ta "$HOME/lo2ta"
  cp "$HOME/lo2ta-phone/.env" "$HOME/lo2ta/.env"
  cd "$HOME/lo2ta" && "$HOME/.local/bin/uv" sync --frozen --no-dev
'

# Runner: keeps the phone awake for the worker, updates the code, restarts after any error.
cat > "$HOME/lo2ta-phone/run.sh" <<'RUN'
#!/data/data/com.termux/files/usr/bin/bash
termux-wake-lock
while true; do
  proot-distro login debian --termux-home -- bash -c '
    cd "$HOME/lo2ta" && git pull -q --ff-only || true
    cp "$HOME/lo2ta-phone/.env" "$HOME/lo2ta/.env"
    "$HOME/.local/bin/uv" sync --frozen --no-dev -q
    exec "$HOME/.local/bin/uv" run lo2ta-worker run --no-browser
  ' || true
  sleep 60
done
RUN
chmod +x "$HOME/lo2ta-phone/run.sh"

# Start again after the phone restarts (needs the Termux:Boot app, opened once).
mkdir -p "$HOME/.termux/boot"
printf '#!/data/data/com.termux/files/usr/bin/bash\nnohup "$HOME/lo2ta-phone/run.sh" >"$HOME/lo2ta-phone/worker.log" 2>&1 &\n' \
  > "$HOME/.termux/boot/lo2ta.sh"
chmod +x "$HOME/.termux/boot/lo2ta.sh"

rm -f "$ENV_SRC"  # the secret now lives only inside Termux
nohup "$HOME/lo2ta-phone/run.sh" >"$HOME/lo2ta-phone/worker.log" 2>&1 &
echo "Lo2ta worker started. Log: ~/lo2ta-phone/worker.log"
