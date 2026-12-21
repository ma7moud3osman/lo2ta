#!/data/data/com.termux/files/usr/bin/bash
# Lo2ta worker on an Android phone (Termux): reads the stores that block cloud servers
# (Amazon.eg, Amazon.com, Jumia) from the phone's own connection, with no browser.
#
# Run once in Termux (needs the Termux:API app installed):
#   curl -fsSL -o s.sh https://raw.githubusercontent.com/ma7moud3osman/lo2ta/main/deploy/phone/setup.sh
#   bash s.sh
# It needs the file lo2ta-phone.env (LO2TA_DB_URL and the phone worker's token) in the phone's
# Downloads folder the first time; Termux asks once for storage access to read it.
#
# Low battery use (owner's decision 2026-12-21): Android wakes the worker every 15 minutes
# (termux-job-scheduler); it does the waiting tasks on one loop, stops at the first empty queue
# and lets the phone sleep again. Code and packages are updated at most once a day.
# Debian runs inside Termux (proot-distro) because the project's packages have no Android builds.
set -euo pipefail

APP="$HOME/lo2ta-phone"
ENV_SRC="$HOME/storage/downloads/lo2ta-phone.env"
mkdir -p "$APP"

if [ ! -f "$APP/.env" ]; then
  [ -d "$HOME/storage" ] || { termux-setup-storage; sleep 3; }
  if [ ! -f "$ENV_SRC" ]; then
    echo "lo2ta-phone.env is not in Downloads. Put it there and run this again."
    exit 1
  fi
  cp "$ENV_SRC" "$APP/.env"
  chmod 600 "$APP/.env"
fi

# Older versions ran the worker all the time: stop it first (Debian refuses a second login while
# it runs), and its start-at-boot script.
pkill -f "$APP/run.sh" 2>/dev/null || true
pkill -f "proot-distro/containers/debian" 2>/dev/null || true
pkill -9 -f "lo2ta-worker run" 2>/dev/null || true  # can outlive its killed Debian session
rm -f "$APP/run.sh" "$HOME/.termux/boot/lo2ta.sh"
termux-wake-unlock 2>/dev/null || true

export DEBIAN_FRONTEND=noninteractive
pkg update -y -o Dpkg::Options::=--force-confold
pkg install -y -o Dpkg::Options::=--force-confold proot-distro termux-api util-linux
[ -d "$PREFIX/var/lib/proot-distro/containers/debian" ] || [ -d "$PREFIX/var/lib/proot-distro/installed-rootfs/debian" ] || proot-distro install debian

proot-distro login debian --termux-home -- bash -c '
  set -e
  export DEBIAN_FRONTEND=noninteractive
  command -v git >/dev/null || { apt-get update -q && apt-get install -y -q git curl ca-certificates; }
  [ -x "$HOME/.local/bin/uv" ] || curl -LsSf https://astral.sh/uv/install.sh | sh
  [ -d "$HOME/lo2ta/.git" ] || git clone -q https://github.com/ma7moud3osman/lo2ta "$HOME/lo2ta"
  cd "$HOME/lo2ta" && git pull -q --ff-only && "$HOME/.local/bin/uv" sync --frozen --no-dev -q
  touch "$HOME/lo2ta-phone/.updated"
'

# One burst: woken by Android, works until the queue is empty, then lets the phone sleep.
cat > "$APP/burst.sh" <<'BURST'
#!/data/data/com.termux/files/usr/bin/bash
APP="$HOME/lo2ta-phone"
LOG="$APP/worker.log"
[ -f "$LOG" ] && [ "$(stat -c %s "$LOG")" -gt 1000000 ] && tail -c 200000 "$LOG" > "$LOG.tmp" && mv "$LOG.tmp" "$LOG"
exec 9>"$APP/.lock"
flock -n 9 || exit 0  # the previous burst is still working
termux-wake-lock
proot-distro login debian --termux-home -- bash -c '
  cd "$HOME/lo2ta" || exit 1
  if [ -z "$(find "$HOME/lo2ta-phone/.updated" -mmin -1440 2>/dev/null)" ]; then
    git pull -q --ff-only && "$HOME/.local/bin/uv" sync --frozen --no-dev -q && touch "$HOME/lo2ta-phone/.updated"
  fi
  cp "$HOME/lo2ta-phone/.env" .env
  exec "$HOME/.local/bin/uv" run --no-sync lo2ta-worker run --no-browser --exit-when-idle --threads 1 --max-minutes 12
' >>"$LOG" 2>&1
termux-wake-unlock
BURST
chmod +x "$APP/burst.sh"

# Every 15 minutes with a network, kept across restarts of the phone.
termux-job-scheduler --cancel --job-id 1 >/dev/null 2>&1 || true
termux-job-scheduler --job-id 1 --script "$APP/burst.sh" --period-ms 900000 --network any --persisted true

rm -f "$ENV_SRC"  # the secret now lives only inside Termux
"$APP/burst.sh" &
echo "Lo2ta worker scheduled every 15 minutes. Log: ~/lo2ta-phone/worker.log"
