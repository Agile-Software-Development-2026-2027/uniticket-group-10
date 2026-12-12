"""Configura il tunnel SSH verso l'Ollama dell'università (Windows, Linux e macOS).

Scrive il .env, copia la tua chiave SSH nel volume del servizio ollama-tunnel e controlla
che Ollama risponda. Va lanciato una volta, poi basta "docker compose up".

    python scripts/setup_unical_tunnel.py
"""

import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV = ROOT / ".env"
URL = "http://ollama-tunnel.internal:11435"


def ssh_config(alias="unical-ollama"):
    """I valori della voce di ~/.ssh/config, se c'è: fanno da default alle domande."""
    try:
        out = subprocess.run(["ssh", "-G", alias], capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return {}
    conf = {}
    for line in out.splitlines():
        key, _, value = line.partition(" ")
        conf.setdefault(key, value)  # la prima identityfile è quella della voce
    return conf if conf.get("hostname") != alias else {}


def ask(label, default=""):
    value = input(f"{label} [{default}]: ").strip() or default
    if not value:
        sys.exit(f"Manca: {label}")
    return value


def compose(*args, **kwargs):
    result = subprocess.run(["docker", "compose", *args], cwd=ROOT, **kwargs)
    if result.returncode:
        sys.exit(f"docker compose {args[0]} non è riuscito: Docker è acceso?")
    return result


def set_env(values):
    """Sostituisce queste variabili nel .env e lascia com'è tutto il resto."""
    lines = ENV.read_text(encoding="utf-8").splitlines() if ENV.exists() else []
    lines = [line for line in lines if line.split("=", 1)[0].strip() not in values]
    lines += [f"{key}={value}" for key, value in values.items()]
    ENV.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    conf = ssh_config()
    default_target = f"{conf['user']}@{conf['hostname']}" if conf else ""
    target = ask("Utente e IP del server (utente@ip)", default_target)
    port = ask("Porta SSH", conf.get("port", ""))
    key_path = Path(ask("Chiave SSH privata", conf.get("identityfile", "~/.ssh/id_ed25519_unical"))).expanduser()
    if not key_path.is_file():
        sys.exit(f"Chiave non trovata: {key_path}")

    set_env({
        "COMPOSE_PROFILES": "unical",
        "UNICAL_SSH_TARGET": target,
        "UNICAL_SSH_PORT": port,
        "OLLAMA_BASE_URL": URL,
        "JEV_BASE_URL": URL,
    })
    print(".env aggiornato.")

    # Una chiave salvata su Windows può avere i CRLF, che ssh non legge.
    key = key_path.read_bytes().replace(b"\r\n", b"\n")
    # Il .pub vecchio va tolto: ssh lo offrirebbe al server al posto di questa chiave.
    copy = ("umask 077; rm -f /root/.ssh/id_ed25519.pub; cat > /root/.ssh/id_ed25519"
            " && ssh-keygen -y -P '' -f /root/.ssh/id_ed25519 > /dev/null")
    result = subprocess.run(
        ["docker", "compose", "run", "--build", "--rm", "-T", "--no-deps", "ollama-tunnel", "sh", "-c", copy],
        cwd=ROOT, input=key,
    )
    if result.returncode:
        sys.exit("Chiave non valida, o protetta da passphrase (il container non può chiederla).")
    print("Chiave copiata nel volume del container.")

    compose("up", "-d", "--build", "--force-recreate", "ollama-tunnel")
    check = ["exec", "-T", "ollama-tunnel", "wget", "-qO", "/dev/null", "-T", "5", f"{URL}/api/tags"]
    for _ in range(20):
        if subprocess.run(["docker", "compose", *check], cwd=ROOT, capture_output=True).returncode == 0:
            print("Tunnel attivo: Ollama risponde. Ora avvia il progetto con: docker compose up --build")
            return
        time.sleep(3)
    compose("logs", "--tail", "10", "ollama-tunnel")
    sys.exit("Il tunnel non risponde: guarda i log qui sopra.")


if __name__ == "__main__":
    main()
