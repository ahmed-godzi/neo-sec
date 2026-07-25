from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin, urlparse

from flask import Blueprint, flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required, login_user, logout_user

from .extensions import db
from .models import LoginEvent, User
from .security import audit


bp = Blueprint("auth", __name__, url_prefix="/auth")


def is_safe_url(target):
    host_url = urlparse(request.host_url)
    redirect_url = urlparse(urljoin(request.host_url, target))
    return redirect_url.scheme in ("http", "https") and host_url.netloc == redirect_url.netloc


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))
    if request.method == "POST":
        ip_address = request.headers.get("X-Forwarded-For", request.remote_addr)
        recent_failures = LoginEvent.query.filter(
            LoginEvent.ip_address == ip_address,
            LoginEvent.success.is_(False),
            LoginEvent.occurred_at >= datetime.now(timezone.utc) - timedelta(minutes=1),
        ).count()
        if recent_failures >= 10:
            return render_template("error.html", code=429, message="Too many sign-in attempts. Try again in one minute."), 429
        identity = request.form.get("identity", "").strip().lower()
        password = request.form.get("password", "")
        user = User.query.filter((User.username.ilike(identity)) | (User.email.ilike(identity))).first()
        success = bool(user and user.is_active and user.check_password(password))
        db.session.add(LoginEvent(
            user_id=user.id if user else None,
            username_attempted=identity,
            success=success,
            ip_address=ip_address,
            user_agent=request.user_agent.string[:300],
        ))
        if success:
            login_user(user, remember=bool(request.form.get("remember")))
            session.permanent = True
            user.last_login_at = datetime.now(timezone.utc)
            user.last_login_ip = request.headers.get("X-Forwarded-For", request.remote_addr)
            db.session.commit()
            next_url = request.args.get("next")
            return redirect(next_url if next_url and is_safe_url(next_url) else url_for("main.dashboard"))
        db.session.commit()
        flash("Invalid credentials or inactive account.", "danger")
    return render_template("auth/login.html")


@bp.post("/logout")
@login_required
def logout():
    audit("logout", "user", current_user.id, f"{current_user.full_name} signed out")
    db.session.commit()
    logout_user()
    flash("You have been signed out securely.", "success")
    return redirect(url_for("auth.login"))
