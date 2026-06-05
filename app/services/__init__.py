from app.services.audit_service import log_audit
from app.services.registration_service import cancel_registration, register_for_slot
from app.services.user_service import ensure_user, get_user_by_telegram, user_has_role

__all__ = [
    "cancel_registration",
    "ensure_user",
    "get_user_by_telegram",
    "log_audit",
    "register_for_slot",
    "user_has_role",
]
