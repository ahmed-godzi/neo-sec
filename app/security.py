from functools import wraps

from flask import abort, request
from flask_login import current_user

from .extensions import db
from .models import AuditLog


def permission_required(code):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if not current_user.is_authenticated or not current_user.can(code):
                abort(403)
            return view(*args, **kwargs)
        return wrapped
    return decorator


def audit(action, entity_type, entity_id=None, summary=None):
    entry = AuditLog(
        user_id=current_user.id if current_user.is_authenticated else None,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else None,
        summary=summary,
        ip_address=request.headers.get("X-Forwarded-For", request.remote_addr),
    )
    db.session.add(entry)

