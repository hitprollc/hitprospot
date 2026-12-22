"""Outils en ligne de commande : python -m app.cli <commande>

  create-admin <email> <mot_de_passe>   crée (ou réinitialise) un administrateur
  reset-2fa <email>                      retire la double authentification d'un compte (téléphone perdu)
  seed-demo                              ajoute le routeur simulé et les données de démo
  sync                                   lance une synchronisation immédiate
  wg-peers                               réécrit le fichier des pairs WireGuard
  backup                                 lance une sauvegarde chiffrée immédiate
  restore <fichier.hpsb>                 restaure une sauvegarde (services arrêtés ; ÉCRASE la base)
  extract <fichier.hpsb> <dossier>       extrait les exports MikroTik (.rsc) et la clé d'origine
"""
import sys

from sqlalchemy import func, select

from .db import SessionLocal
from .models import Role, User
from .security import hash_password


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 1
    db = SessionLocal()
    cmd = argv[0]
    if cmd == "create-admin" and len(argv) == 3:
        u = db.execute(select(User).where(func.lower(User.email) == argv[1].lower())).scalar_one_or_none()
        if u:
            u.password_hash, u.role, u.is_active = hash_password(argv[2]), Role.admin, True
            u.failed_logins, u.locked_until = 0, None  # lève le verrouillage anti force brute
            u.token_version = (u.token_version or 0) + 1
        else:
            db.add(User(email=argv[1], full_name="Administrateur", password_hash=hash_password(argv[2]), role=Role.admin))
        db.commit()
        print("Administrateur prêt :", argv[1])
    elif cmd == "reset-2fa" and len(argv) == 2:
        from .services import totp
        u = db.execute(select(User).where(func.lower(User.email) == argv[1].lower())).scalar_one_or_none()
        if not u:
            print("Compte introuvable :", argv[1])
            return 1
        totp.disable(u)
        u.failed_logins, u.locked_until = 0, None
        u.token_version = (u.token_version or 0) + 1
        db.commit()
        print("Double authentification retirée :", argv[1])
    elif cmd == "seed-demo":
        from .seed import seed_demo
        seed_demo(db)
        print("Données de démonstration créées")
    elif cmd == "sync":
        from .services.sync import sync_all
        for r in sync_all(db):
            print(r)
    elif cmd == "wg-peers":
        from .services.wireguard import write_peers_file
        print(write_peers_file(db) or "dossier WireGuard absent")
    elif cmd == "backup":
        from .services.backups import run_backup
        r = run_backup(db, "manual")
        print(r.status, r.filename, r.error)
        return 0 if r.status != "failed" else 2
    elif cmd == "extract" and len(argv) == 3:
        import getpass
        import os
        from pathlib import Path

        from .services.backups import BackupError, open_archive
        try:
            _, files = open_archive(Path(argv[1]).read_bytes(),
                                    os.environ.get("HPS_RESTORE_PASSPHRASE") or getpass.getpass("Phrase secrète : "))
        except BackupError as e:
            print("ERREUR :", e)
            return 2
        out = Path(argv[2])
        out.mkdir(parents=True, exist_ok=True, mode=0o700)
        for name, data in files.items():
            if name.startswith("routers/") or name == "secret_key.txt":
                dst = out / Path(name).name
                fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "wb") as f:
                    f.write(data)
                print("écrit :", dst)
    elif cmd == "restore" and len(argv) == 2:
        db.close()
        return _restore(argv[1])
    else:
        print(__doc__)
        return 1
    return 0


def _restore(path: str) -> int:
    """Restauration : à lancer API et worker ARRÊTÉS (voir docs/UTILISATION.md, section 8)."""
    import getpass
    import os
    from pathlib import Path

    from alembic.config import Config
    from alembic.script import ScriptDirectory

    from .services.backups import BackupError, open_archive, restore

    blob = Path(path).read_bytes()
    phrase = os.environ.get("HPS_RESTORE_PASSPHRASE") or getpass.getpass("Phrase secrète de la sauvegarde : ")
    try:
        manifest, _ = open_archive(blob, phrase)
    except BackupError as e:
        print("ERREUR :", e)
        return 2
    print(f"Sauvegarde du {manifest.get('created_at')} (révision {manifest.get('alembic_revision')}) : intégrité vérifiée.")
    print("Cette opération REMPLACE toutes les données actuelles de la base.")
    if os.environ.get("HPS_RESTORE_CONFIRM") != "RESTAURER" and input("Tapez RESTAURER pour continuer : ").strip() != "RESTAURER":
        print("Annulé.")
        return 1
    cfg = Config(str(Path(__file__).resolve().parent.parent / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parent.parent / "alembic"))
    known = {s.revision for s in ScriptDirectory.from_config(cfg).walk_revisions()}
    try:
        res = restore(blob, phrase, known)
    except BackupError as e:
        print("ERREUR :", e)
        return 2
    print("Base restaurée. Les migrations éventuelles s'appliqueront au redémarrage de l'API.")
    if not res["secret_key_matches"]:
        print("ATTENTION : HPS_SECRET_KEY de ce serveur diffère de celle de la sauvegarde.")
        print("Sans la clé d'origine, les mots de passe des routeurs et les clés de paiement sont illisibles.")
        print("Remplacez HPS_SECRET_KEY dans .env par la valeur contenue dans l'archive :")
        print("  python -m app.cli extract <fichier.hpsb> <dossier>   (écrit secret_key.txt dans le dossier)")
    for name in res["routers"]:
        print("Configuration routeur incluse :", name)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
