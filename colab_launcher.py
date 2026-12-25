# @title ⚡ VisuelBot — Colab Launcher
# @markdown Colle tout ce fichier dans UNE cellule Google Colab et lance-la.
# @markdown Les valeurs du panneau 🔑 Secrets de Colab prennent le dessus sur ce formulaire.

API_ID = 0  # @param {type:"integer"}
API_HASH = ""  # @param {type:"string"}
BOT_TOKEN = ""  # @param {type:"string"}
OWNER_ID = 0  # @param {type:"integer"}

# @markdown ### 📢 Publication
# @markdown ID du canal (ex. -1001234567890) et son @ affiché sous l'affiche.
# @markdown Tu pourras aussi les régler plus tard depuis le bot : /admin → Canaux.
CHANNEL_ID = 0  # @param {type:"integer"}
CHANNEL_TAG = ""  # @param {type:"string"}

# @markdown ### 📦 Dépôt GitHub
# @markdown Pour un dépôt privé, ajoute un token en lecture dans les Secrets Colab (`GITHUB_TOKEN`).
GITHUB_REPO = "https://github.com/TON_COMPTE/VisuelBot.git"  # @param {type:"string"}
GITHUB_BRANCH = "main"  # @param {type:"string"}
GITHUB_TOKEN = ""  # @param {type:"string"}

# @markdown ### 💾 Stockage
# @markdown La base (réglages, accès, historique) tourne en LOCAL (SQLite est instable sur Drive)
# @markdown et une copie est sauvegardée sur Drive toutes les 5 minutes, restaurée au prochain démarrage.
DRIVE_DIR = "/content/drive/MyDrive/VisuelBot"  # @param {type:"string"}
DOWNLOAD_DIR = "/content/downloads"  # @param {type:"string"}

# @markdown ### 🔑 TMDB (visuels 4K / 1080p)
# @markdown Clé gratuite : themoviedb.org → Paramètres → API. Colle la « Clé API » ou le « Jeton d'accès ».
TMDB_API_KEY = ""  # @param {type:"string"}
# @markdown Lien dont l'aperçu s'affiche sous la fiche ("none" = aucun).
INFO_PREVIEW_URL = "https://www.nautiljon.com/animes/"  # @param {type:"string"}
TITLE_RESULTS = 6  # @param {type:"integer"}

# ─────────────────────────────────────────────────────────────────────────────
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

BASE_DIR = Path("/content/VisuelBot")
LOCAL_DATA = Path("/content/visuelbot_data")
BACKUP_EVERY_S = 300

# Fichiers sans lesquels le bot ne démarre pas : vérifiés AVANT le lancement.
REQUIRED_FILES = (
    "main.py", "requirements.txt",
    "core/__init__.py", "core/config.py", "core/database.py", "core/migrations.py", "core/session.py",
    "services/__init__.py", "services/access.py", "services/adminops.py", "services/anilist.py",
    "services/botsettings.py", "services/broadcast.py", "services/cancel.py", "services/channels.py",
    "services/drafts.py", "services/errors.py", "services/fr.py", "services/guard.py",
    "services/history.py", "services/http.py", "services/imaging.py", "services/infocard.py",
    "services/lookup.py", "services/media.py", "services/publisher.py", "services/tg.py",
    "services/tmdb.py", "services/ui.py", "services/usersettings.py", "services/visuals.py",
    "plugins/__init__.py", "plugins/admin.py", "plugins/options.py", "plugins/start.py", "plugins/visuel.py",
)


def _log(level: str, message: str) -> None:
    icons = {"INFO": "ℹ️", "OK": "✅", "WARN": "⚠️", "ERR": "❌", "STEP": "🔧"}
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {icons.get(level, '')} {message}", flush=True)


def _secret(name: str, default: object = "") -> str:
    """Secret Colab d'abord, puis variable d'environnement, puis défaut."""
    try:
        from google.colab import userdata  # type: ignore

        value = userdata.get(name)
        if value is not None and str(value).strip():
            return str(value).strip()
    except Exception:
        pass
    return str(os.environ.get(name, default)).strip()


def _run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, check=True, text=True, **kw)


# ── Environnement ────────────────────────────────────────────────────────────
def collect_env(form: dict, secret=_secret) -> dict[str, str]:
    """Construit le .env du bot. Un secret Colab non vide écrase la valeur du formulaire."""
    def pick(name: str) -> str:
        value = secret(name, "")
        return value if value else str(form.get(name, "") or "")

    def number(name: str) -> str:
        value = pick(name)
        return value if value not in ("", "0") else ""

    local_db = str(LOCAL_DATA / "visuelbot.db")
    return {
        "API_ID": number("API_ID"),
        "API_HASH": pick("API_HASH"),
        "BOT_TOKEN": pick("BOT_TOKEN"),
        "OWNER_ID": number("OWNER_ID"),
        "CHANNEL_ID": number("CHANNEL_ID"),
        "CHANNEL_TAG": pick("CHANNEL_TAG"),
        "DATA_DIR": str(LOCAL_DATA),
        "DATABASE_PATH": local_db,
        "DOWNLOAD_DIR": pick("DOWNLOAD_DIR") or "/content/downloads",
        "TMDB_API_KEY": pick("TMDB_API_KEY"),
        "INFO_PREVIEW_URL": pick("INFO_PREVIEW_URL") or "https://www.nautiljon.com/animes/",
        "TITLE_RESULTS": pick("TITLE_RESULTS") or "6",
        "VBOT_RUNTIME": "colab",
    }


def validate(env: dict[str, str]) -> list[str]:
    problems = []
    for key in ("API_ID", "API_HASH", "BOT_TOKEN", "OWNER_ID"):
        if not env.get(key):
            problems.append(f"{key} manquant (formulaire ou Secrets Colab)")
    if env.get("API_ID") and not env["API_ID"].isdigit():
        problems.append("API_ID doit être un nombre")
    if env.get("BOT_TOKEN") and ":" not in env["BOT_TOKEN"]:
        problems.append("BOT_TOKEN invalide (format 123456:ABC…)")
    return problems


def write_env_file(env: dict[str, str], path: Path) -> None:
    lines = [f"{key}={value}" for key, value in env.items() if value != ""]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    path.chmod(0o600)  # contient le token du bot


# Une phrase propre à la DERNIÈRE version de chaque fichier modifié au fil des étapes.
# Un fichier présent mais sans elle est une ancienne copie à remplacer.
REQUIRED_MARKERS = {
    "core/config.py": ("tmdb_key", "info_preview_url"),
    "core/session.py": ("get_db",),
    "core/migrations.py": ("CREATE TABLE publications",),
    "main.py": ("missing_setup", "VBOT_RUNTIME"),
    "services/tmdb.py": ("find_match", "fetch_visuals"),
    "services/infocard.py": ("info_text",),
    "services/publisher.py": ("publish_post",),
    "plugins/visuel.py": ("visual_callback",),
    "requirements.txt": ("aiosqlite", "Pillow"),
}


def outdated_files(base: Path) -> list[str]:
    """Fichiers présents mais d'une ancienne version (copie GitHub pas à jour)."""
    old = []
    for name, markers in REQUIRED_MARKERS.items():
        path = base / name
        if not path.is_file():
            continue  # absent : signalé par missing_files
        text = path.read_text(encoding="utf-8", errors="replace")
        if not all(marker in text for marker in markers):
            old.append(name)
    return old


def missing_files(base: Path) -> list[str]:
    """Fichiers du projet absents du dépôt (oubli lors de la copie sur GitHub)."""
    return [name for name in REQUIRED_FILES if not (base / name).is_file()]


def run_bot(cmd: list[str], cwd: Path, env: dict[str, str], keep: int = 40) -> tuple[int, list[str], bool]:
    """Lance le bot en AFFICHANT sa sortie dans la cellule.

    Colab n'affiche pas ce qu'écrit un sous-processus qui hérite de la sortie :
    sans ce relais, un plantage au démarrage reste invisible. Retourne
    (code de sortie, dernières lignes, interrompu par l'utilisateur).
    """
    from collections import deque

    tail: deque[str] = deque(maxlen=keep)
    process = subprocess.Popen(
        cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, bufsize=1, errors="replace",
    )
    interrupted = False
    try:
        assert process.stdout is not None
        for line in process.stdout:
            print(line, end="", flush=True)
            tail.append(line)
        code = process.wait()
    except KeyboardInterrupt:
        interrupted = True
        process.terminate()
        try:
            code = process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            process.kill()
            code = process.wait()
    return code, list(tail), interrupted


def mask(text: str, secret: str) -> str:
    return text.replace(secret, "***") if secret else text


# ── Installation ─────────────────────────────────────────────────────────────
def _mount_drive() -> None:
    try:
        from google.colab import drive  # type: ignore

        drive.mount("/content/drive", force_remount=False)
    except Exception as exc:
        _log("WARN", f"Drive non monté ({exc}) : la base ne sera pas sauvegardée.")


def _clone_or_update(repo: str, branch: str, token: str) -> None:
    url = repo
    if token and repo.startswith("https://"):
        url = repo.replace("https://", f"https://{quote(token, safe='')}@", 1)
    try:
        if (BASE_DIR / ".git").is_dir():
            _log("STEP", "Mise à jour du dépôt…")
            _run(["git", "-C", str(BASE_DIR), "fetch", "--depth", "1", url, branch], capture_output=True)
            _run(["git", "-C", str(BASE_DIR), "reset", "--hard", "FETCH_HEAD"], capture_output=True)
        else:
            _log("STEP", "Clonage du dépôt…")
            shutil.rmtree(BASE_DIR, ignore_errors=True)
            _run(["git", "clone", "--depth", "1", "--branch", branch, url, str(BASE_DIR)], capture_output=True)
    except subprocess.CalledProcessError as exc:
        raise SystemExit(f"❌ Git a échoué : {mask((exc.stderr or exc.stdout or '').strip(), token)}")


def _install(env: dict[str, str]) -> None:
    _log("STEP", "Installation des paquets Python…")
    _run([sys.executable, "-m", "pip", "install", "-q", "-r", str(BASE_DIR / "requirements.txt")])


# ── Base de données : locale + copie sur Drive ───────────────────────────────
def restore_db(drive_dir: Path, local_db: Path) -> bool:
    """Reprend la sauvegarde Drive si la base locale n'existe pas encore."""
    backup = drive_dir / "visuelbot.db"
    if local_db.exists() or not backup.is_file():
        return False
    local_db.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(backup, local_db)
    return True


def backup_db(local_db: Path, drive_dir: Path) -> bool:
    """Copie cohérente de la base (API de sauvegarde SQLite, même pendant les écritures)."""
    if not local_db.is_file():
        return False
    drive_dir.mkdir(parents=True, exist_ok=True)
    target = drive_dir / "visuelbot.db.tmp"
    src = sqlite3.connect(local_db)
    try:
        dst = sqlite3.connect(target)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    os.replace(target, drive_dir / "visuelbot.db")
    return True


def _backup_loop(local_db: Path, drive_dir: Path, stop: threading.Event) -> None:
    while not stop.wait(BACKUP_EVERY_S):
        try:
            backup_db(local_db, drive_dir)
        except Exception as exc:
            _log("WARN", f"Sauvegarde de la base impossible : {exc}")


# ── Lancement ────────────────────────────────────────────────────────────────
def main() -> None:
    form = {k: globals().get(k) for k in (
        "API_ID", "API_HASH", "BOT_TOKEN", "OWNER_ID", "CHANNEL_ID", "CHANNEL_TAG", "DOWNLOAD_DIR",
        "TMDB_API_KEY", "INFO_PREVIEW_URL", "TITLE_RESULTS")}
    _mount_drive()
    env = collect_env(form)
    problems = validate(env)
    if problems:
        raise SystemExit("❌ Configuration incomplète :\n  • " + "\n  • ".join(problems))

    _clone_or_update(_secret("GITHUB_REPO", GITHUB_REPO) or GITHUB_REPO,
                     _secret("GITHUB_BRANCH", GITHUB_BRANCH) or GITHUB_BRANCH,
                     _secret("GITHUB_TOKEN", GITHUB_TOKEN))
    absent = missing_files(BASE_DIR)
    if absent:
        raise SystemExit(
            "❌ Fichiers manquants dans ton dépôt GitHub :\n  • " + "\n  • ".join(absent)
            + "\n\nAjoute-les (même dossier, même nom), pousse, puis relance la cellule."
        )
    old = outdated_files(BASE_DIR)
    if old:
        raise SystemExit(
            "❌ Ces fichiers de ton dépôt GitHub sont d'une ancienne version :\n  • " + "\n  • ".join(old)
            + "\n\nRemplace-les par ceux de la dernière version (les fichiers du projet), pousse, puis relance la cellule."
        )
    _install(env)

    drive_dir, local_db = Path(DRIVE_DIR), LOCAL_DATA / "visuelbot.db"
    LOCAL_DATA.mkdir(parents=True, exist_ok=True)
    if restore_db(drive_dir, local_db):
        _log("OK", "Base restaurée depuis Drive.")
    write_env_file(env, BASE_DIR / ".env")

    stop = threading.Event()
    threading.Thread(target=_backup_loop, args=(local_db, drive_dir, stop), daemon=True).start()
    _log("OK", "Démarrage du bot. Interrompre la cellule pour l'arrêter.")
    started = time.monotonic()
    try:
        code, tail, interrupted = run_bot([sys.executable, "main.py"], BASE_DIR, {**os.environ, **env})
    finally:
        stop.set()
    lasted = time.monotonic() - started

    if interrupted or code == 0:
        _log("INFO", "Bot arrêté.")
    else:
        _log("ERR", f"Le bot s'est arrêté tout seul (code {code}) après {lasted:.0f} s. La cause est dans les lignes ci-dessus.")
        if lasted < 30:
            _log("INFO", "Arrêt immédiat : c'est presque toujours un fichier manquant (ModuleNotFoundError), "
                         "un identifiant faux dans le formulaire (API_ID, API_HASH, BOT_TOKEN) ou un paquet non installé.")
    try:
        if backup_db(local_db, drive_dir):
            _log("OK", "Base sauvegardée sur Drive.")
    except Exception as exc:
        _log("WARN", f"Dernière sauvegarde impossible : {exc}")
    if not (interrupted or code == 0):
        raise SystemExit(code or 1)


if __name__ == "__main__":
    main()
