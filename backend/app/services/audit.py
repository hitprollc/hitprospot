from sqlalchemy.orm import Session

from ..models import AuditLog, User


def audit(db: Session, user: User | None, action: str, entity: str = "", entity_id="", **details) -> None:
    db.add(AuditLog(user_id=user.id if user else None, action=action, entity=entity, entity_id=str(entity_id), details=details))
