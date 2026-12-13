"""Configura il tunnel SSH verso l'Ollama dell'università (Windows, Linux e macOS).

Scrive il .env, crea una chiave SSH nel volume del servizio ollama-tunnel e la autorizza sul
server: la password dell'account serve solo la prima volta e non viene salvata.
Poi basta "docker compose up".

    python scripts/setup_unical_tunnel.py
"""

import platform
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV = ROOT / ".env"
URL = "http://ollama-tunnel.internal:11435"

# Gira dentro il container: crea la chiave se manca e, se il server non la accetta ancora,
# la aggiunge ad authorized_keys entrando con la password (la chiede ssh sul terminale).
SETUP = r"""
set -e
key=/root/.ssh/id_ed25519
[ -f $key ] || ssh-keygen -q -t ed25519 -N "" -C "ollama-tunnel@$KEY_NAME" -f $key
opts="-p $UNICAL_SSH_PORT -o StrictHostKeyChecking=accept-new"
if ssh $opts -o BatchMode=yes "$UNICAL_SSH_TARGET" true 2>/dev/null; then
  echo "La chiave è già autorizzata sul server."
else
  echo "Password dell'account $UNICAL_SSH_TARGET (serve solo ora, non viene salvata):"
  pub=$(cat $key.pub 2>/dev/null || ssh-keygen -y -P "" -f $key)
  echo "$pub" | ssh $opts -o PubkeyAuthentication=no "$UNICAL_SSH_TARGET" "$AUTHORIZE"
fi
"""

# Gira sul server: toglie la chiave vecchia dello stesso computer (stesso commento
# ollama-tunnel@nome-pc) e aggiunge la nuova. Le altre chiavi restano come sono.
AUTHORIZE = r"""
k=$(cat); f=~/.ssh/authorized_keys
mkdir -p ~/.ssh && chmod 700 ~/.ssh && touch "$f" && chmod 600 "$f"
awk -v c="${k##* }" '!(c ~ /^ollama-tunnel@/ && $NF == c)' "$f" > "$f.tmp"
echo "$k" >> "$f.tmp" && cat "$f.tmp" > "$f" && rm "$f.tmp"
"""


def read_env():
    if not ENV.exists():
        return {}
    lines = ENV.read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines if "=" in line and not line.lstrip().startswith("#"))


def set_env(values):
    """Sostituisce queste variabili nel .env e lascia com'è tutto il resto."""
    lines = ENV.read_text(encoding="utf-8").splitlines() if ENV.exists() else []
    lines = [line for line in lines if line.split("=", 1)[0].strip() not in values]
    lines += [f"{key}={value}" for key, value in values.items()]
    ENV.write_text("\n".join(lines) + "\n", encoding="utf-8")


def ask(label, default):
    value = input(f"{label} [{default}]: ").strip() or default
    if not value:
        sys.exit(f"Manca: {label}")
    return value


def compose(*args, **kwargs):
    return subprocess.run(["docker", "compose", *args], cwd=ROOT, **kwargs)


def main():
    env = read_env()
    target = ask("Utente e IP del server (utente@ip)", env.get("UNICAL_SSH_TARGET", ""))
    port = ask("Porta SSH", env.get("UNICAL_SSH_PORT", ""))
    set_env({
        "COMPOSE_PROFILES": "unical",
        "UNICAL_SSH_TARGET": target,
        "UNICAL_SSH_PORT": port,
        "OLLAMA_BASE_URL": URL,
        "JEV_BASE_URL": URL,
    })
    print(".env aggiornato.")

    name = re.sub(r"[^A-Za-z0-9._-]", "-", platform.node()) or "pc"
    setup = compose("run", "--build", "--rm", "--no-deps", "-e", f"KEY_NAME={name}",
                    "-e", f"AUTHORIZE={AUTHORIZE}", "ollama-tunnel", "sh", "-c", SETUP)
    if setup.returncode:
        sys.exit("Chiave non autorizzata: controlla Docker, utente@ip, porta e password.")

    if compose("up", "-d", "--build", "--force-recreate", "ollama-tunnel").returncode:
        sys.exit("docker compose up non è riuscito.")
    check = ["exec", "-T", "ollama-tunnel", "wget", "-qO", "/dev/null", "-T", "5", f"{URL}/api/tags"]
    for _ in range(20):
        if compose(*check, capture_output=True).returncode == 0:
            print("Tunnel attivo: Ollama risponde. Ora avvia il progetto con: docker compose up --build")
            return
        time.sleep(3)
    compose("logs", "--tail", "10", "ollama-tunnel")
    sys.exit("Il tunnel non risponde: guarda i log qui sopra.")


if __name__ == "__main__":
    main()
