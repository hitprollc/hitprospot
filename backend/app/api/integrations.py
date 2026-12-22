from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import admin_only
from ..models import User
from ..payments.base import PaymentError
from ..payments.registry import PROVIDERS, get_provider
from ..services import integrations
from ..services.audit import audit

router = APIRouter(prefix="/api/integrations", tags=["integrations"])


@router.get("")
def read_integrations(db: Session = Depends(get_db), _: User = Depends(admin_only)):
    return integrations.public_view(db)


@router.put("/{name}")
def write_integration(name: str, values: dict = Body(...), db: Session = Depends(get_db), me: User = Depends(admin_only)):
    if name not in integrations.SCHEMA:
        raise HTTPException(404, "Intégration inconnue")
    try:
        if name == "backup" and values.get("passphrase"):
            from ..services.backups import check_passphrase

            check_passphrase(str(values["passphrase"]).strip())
        integrations.update(db, name, values)
    except ValueError as e:
        raise HTTPException(422, str(e))
    # journal d'audit : noms des champs modifiés seulement, jamais les valeurs
    audit(db, me, "integration_update", "integration", name, fields=sorted(k for k, v in values.items() if v is not None))
    db.commit()
    return integrations.public_view(db)[name]


@router.post("/{name}/test")
def test_integration(name: str, db: Session = Depends(get_db), _: User = Depends(admin_only)):
    if name == "whatsapp":
        from ..services.notify import configured, notify

        if not configured(integrations.get(db, "whatsapp")):
            return {"ok": False, "message": "Renseignez l'ID du numéro, le jeton, les destinataires et le modèle"}
        res = notify(db, "test", "Message de test HitProSpot : les notifications WhatsApp fonctionnent.")
        failed = [n for n in res if n.status != "sent"]
        if failed:
            return {"ok": False, "message": failed[0].error}
        return {"ok": True, "message": f"Envoyé à {len(res)} destinataire(s)"}
    if name == "backup":
        from ..services.backups import s3_client, s3_configured

        conf = integrations.get(db, "backup")
        if not s3_configured(conf):
            return {"ok": False, "message": "Renseignez le compartiment, la clé d'accès et la clé secrète"}
        key = f"{conf.get('s3_prefix') or ''}.hitprospot-test"
        try:
            c = s3_client(conf)
            c.put_object(Bucket=conf["s3_bucket"], Key=key, Body=b"test")
            c.delete_object(Bucket=conf["s3_bucket"], Key=key)
            return {"ok": True, "message": f"Écriture et suppression réussies dans {conf['s3_bucket']}"}
        except Exception as e:  # botocore
            return {"ok": False, "message": f"Erreur S3 : {e}"[:500]}
    if name == "monitoring":
        from ..services.heartbeat import ping

        ok, msg = ping(db, force=True)
        return {"ok": ok, "message": msg}
    if name not in PROVIDERS or name == "demo":
        raise HTTPException(400, "Test disponible pour les fournisseurs de paiement")
    try:
        return {"ok": True, "message": get_provider(name, db).test()}
    except PaymentError as e:
        return {"ok": False, "message": str(e)}
    except Exception as e:  # réseau, réponse inattendue
        return {"ok": False, "message": f"Erreur : {e}"}
