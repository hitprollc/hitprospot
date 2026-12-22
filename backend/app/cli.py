"""Outils en ligne de commande : python -m app.cli <commande>

  create-admin <email> <mot_de_passe>   crée (ou réinitialise) un administrateur
  seed-demo                              ajoute le routeur simulé et les données de démo
  sync                                   lance une synchronisation immédiate
  wg-peers                               réécrit le fichier des pairs WireGuard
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
    else:
        print(__doc__)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
