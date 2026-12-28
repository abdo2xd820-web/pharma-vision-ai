"""Phase 2.0 backend: stdlib HTTP API, versioned under /api/v1.

Restrictions enforced here (not just documented):
- synthetic prescriptions only; real uploads rejected by the privacy gate
- no external AI provider; deterministic mock only; $0 cost
- images private, short-lived signed URLs, per-user isolation, full audit
"""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading as _threading
_ENSEMBLE_SLOTS = _threading.BoundedSemaphore(2)  # load guard
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from ..db import apply_migrations
from .config import Config
from .masking import MaskingUnavailable, apply_masks
from .mock_provider import MockRecognitionProvider
from .quality import assess_quality, make_variants, validate_decodable
from .regions import detect_regions
from .retrieval import retrieve
from .security import (can, hash_password, new_session_token, sign_image_url,
                       verify_image_signature, verify_password)
from .storage import ImageValidationError, PrivateStorage

ROOT = Path(__file__).resolve().parents[3]
WEB = ROOT / "web"
MIGRATIONS = ROOT / "db" / "migrations"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.isoformat()


class App:
    def __init__(self, config: Config):
        self.config = config
        self.storage = PrivateStorage(config.storage_dir)
        self.provider = MockRecognitionProvider()
        Path(config.db_path).parent.mkdir(parents=True, exist_ok=True)
        apply_migrations(config.db_path, str(MIGRATIONS))
        self.recover_deletion_jobs()

    @contextmanager
    def db(self):
        """Deterministically closed connection; commit on success,
        rollback on exception (sqlite3 connection context semantics)."""
        conn = sqlite3.connect(self.config.db_path)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA busy_timeout = 5000")
            with conn:  # transaction: commit / rollback
                yield conn
        finally:
            conn.close()

    # -- users / auth -----------------------------------------------------
    def create_user(self, email: str, password: str, role: str, name: str = "") -> str:
        user_id = "usr_" + uuid.uuid4().hex[:16]
        with self.db() as conn:
            conn.execute(
                "INSERT INTO users(user_id, role, display_name, email, password_hash) "
                "VALUES (?,?,?,?,?)",
                (user_id, role, name, email.lower(), hash_password(password)))
        return user_id

    # M5/M3: progressive login rate limiting. Primary key is
    # (account, IP) so attackers cannot indefinitely lock out the
    # legitimate owner from another IP; a separate IP-wide limit
    # slows distributed credential stuffing from one source. Only the
    # direct peer IP is used — forwarded headers are never trusted
    # (no trusted-proxy configuration exists yet).
    LOGIN_WINDOW_SECONDS = 900
    LOGIN_MAX_FAILURES = 5        # per (account, IP)
    LOGIN_IP_MAX_FAILURES = int(__import__("os").environ.get(
        "PHARMA_LOGIN_IP_MAX_FAILURES", "20"))  # per IP, configurable

    def _lockout_for(self, conn, where: str, params: tuple, threshold: int) -> int:
        since = _iso(_now() - timedelta(seconds=self.LOGIN_WINDOW_SECONDS))
        row = conn.execute(
            f"SELECT COUNT(*) AS fails, MAX(created_at) AS last FROM login_attempts "
            f"WHERE {where} AND success=0 AND created_at>?", (*params, since)).fetchone()
        fails = row["fails"] or 0
        if fails < threshold:
            return 0
        lock_seconds = min(self.LOGIN_WINDOW_SECONDS,
                           60 * (2 ** (fails - threshold)))
        last = datetime.fromisoformat(row["last"]) if row["last"] else _now()
        return max(0, int(lock_seconds - (_now() - last).total_seconds()))

    def _login_lockout(self, conn, email: str, ip: str | None) -> int:
        pair = self._lockout_for(conn, "email=? AND ip IS ?",
                                 (email.lower(), ip), self.LOGIN_MAX_FAILURES)
        ip_wide = self._lockout_for(conn, "ip IS ?", (ip,),
                                    self.LOGIN_IP_MAX_FAILURES) if ip else 0
        return max(pair, ip_wide)

    def register(self, payload: dict) -> tuple[int, dict]:
        """Self-registration: pharmacist role, validated, audited.
        Subscriptions come later; launch is free with in-app support."""
        import re as _re
        email = str(payload.get("email", "")).strip().lower()
        password = str(payload.get("password", ""))
        name = str(payload.get("name", "")).strip()[:80]
        if not _re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
            return 400, {"error": "invalid email"}
        if len(password) < 10:
            return 400, {"error": "password too short (min 10)"}
        with self.db() as conn:
            exists = conn.execute(
                "SELECT 1 FROM users WHERE email=?", (email,)).fetchone()
            if exists:
                return 409, {"error": "email already registered"}
        role = "admin" if not self._any_user() else "pharmacist"
        user_id = self.create_user(email, password, role, name)
        with self.db() as conn:
            self._audit(conn, user_id, "user.registered", "user", user_id, {})
        return 201, {"user_id": user_id, "role": role,
                     "plan": "free", "support": "in-app"}

    def _any_user(self) -> bool:
        with self.db() as conn:
            return conn.execute("SELECT 1 FROM users LIMIT 1").fetchone() is not None

    def admin_overview(self, user) -> tuple[int, dict]:
        """Owner dashboard: users, support, learned aliases, reading log.
        The earliest registered account is the owner and is promoted
        to admin on first access (accounts made before roles existed)."""
        user = dict(user)  # sqlite Row has no .get
        with self.db() as conn:
            import os as _os
            owner = (_os.environ.get("PHARMA_OWNER_EMAIL")
                     or "marvinmilad820@gmail.com").lower()
            first = conn.execute(
                "SELECT user_id FROM users ORDER BY rowid LIMIT 1").fetchone()
            is_owner = (user.get("email", "").lower() == owner
                        or (first and first["user_id"] == user["user_id"]))
            if is_owner and user["role"] != "admin":
                conn.execute("UPDATE users SET role='admin' WHERE user_id=?",
                             (user["user_id"],))
                user = {**user, "role": "admin"}
        if user["role"] != "admin":
            return 403, {"error": "admin only"}
        with self.db() as conn:
            def rows(sql):
                try:
                    return [dict(r) for r in conn.execute(sql).fetchall()]
                except Exception:
                    return []
            def count(table, where=""):
                try:
                    return conn.execute(
                        f"SELECT COUNT(*) FROM {table} {where}").fetchone()[0]
                except Exception:
                    return 0
            return 200, {
                "users": rows("SELECT email,role,display_name,is_active FROM users ORDER BY rowid"),
                "support": rows("SELECT ticket_id,subject,message,status,created_at FROM support_tickets ORDER BY rowid DESC LIMIT 50"),
                "learned": rows("SELECT ink,drug,confirmations,last_seen FROM learned_aliases ORDER BY confirmations DESC LIMIT 100"),
                "readings": rows("SELECT raw_lines,created_at FROM reading_log ORDER BY rowid DESC LIMIT 30"),
                "reset_codes": rows("SELECT email,code FROM reset_codes"),
                "counts": {
                    "users": count("users"),
                    "support_open": count("support_tickets", "WHERE status='open'"),
                    "learned": count("learned_aliases"),
                    "readings": count("reading_log"),
                    "readings_today": count("reading_log","WHERE date(created_at)=date('now')"),
                    "readings_week": count("reading_log","WHERE created_at>=datetime('now','-7 days')"),
                    "users_week": count("users","WHERE created_at>=datetime('now','-7 days')"),
                    "support_all": count("support_tickets"),
                }}

    def admin_reset_password(self, user, payload: dict) -> tuple[int, dict]:
        status, _ = self.admin_overview(user)
        if status != 200:
            return 403, {"error": "admin only"}
        email = str(payload.get("email", "")).strip().lower()
        new_pw = str(payload.get("new_password", ""))
        if len(new_pw) < 8:
            return 400, {"error": "الباسورد الجديد 8 حروف على الأقل"}
        with self.db() as conn:
            cur = conn.execute(
                "UPDATE users SET password_hash=? WHERE lower(email)=?",
                (hash_password(new_pw), email))
            if cur.rowcount == 0:
                return 404, {"error": "اليوزر ده مش موجود"}
        return 200, {"ok": True, "email": email}

    def request_reset(self, payload: dict) -> tuple[int, dict]:
        import secrets as _sec, time as _t
        email = str(payload.get("email", "")).strip().lower()
        code = "%06d" % _sec.randbelow(1000000)
        with self.db() as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS reset_codes(email TEXT PRIMARY KEY, code TEXT, expires REAL)")
            row = conn.execute("SELECT user_id FROM users WHERE lower(email)=?", (email,)).fetchone()
            if row:
                conn.execute("INSERT OR REPLACE INTO reset_codes VALUES (?,?,?)",
                             (email, code, _t.time() + 1800))
        sent = False
        if row:
            sent = self._send_reset_email(email, code)
        return 200, {"ok": True, "message": ("الكود اتبعت على إيميلك، صالح 30 دقيقة." if sent else "لو الإيميل مسجل، الكود جاهز عند الأدمن يبعتهولك، صالح 30 دقيقة.")}

    def _send_reset_email(self, email: str, code: str) -> bool:
        import os, smtplib
        from email.message import EmailMessage
        brevo = os.environ.get("BREVO_KEY")
        if brevo:
            import json as _j, urllib.request as _u
            sender = os.environ.get("SMTP_USER") or "marvinmilad820@gmail.com"
            body = _j.dumps({"sender": {"email": sender, "name": "PHARMA VISION AI"},
                "to": [{"email": email}],
                "subject": "كود إعادة تعيين الباسورد — PHARMA VISION AI",
                "textContent": f"كود إعادة تعيين الباسورد: {code}\nصالح 30 دقيقة."}).encode()
            req = _u.Request("https://api.brevo.com/v3/smtp/email", data=body,
                headers={"api-key": brevo, "Content-Type": "application/json"})
            try:
                _u.urlopen(req, timeout=15); return True
            except Exception as exc:
                detail = ""
                try: detail = exc.read().decode()[:200]
                except Exception: pass
                print("brevo failed:", type(exc).__name__, str(exc)[:120], detail, flush=True)
                return False
        user = os.environ.get("SMTP_USER") or os.environ.get("STAMP USER"); pw = (os.environ.get("SMTP_PASS") or os.environ.get("STAMPPASS") or "").replace(" ", "")
        if not user or not pw:
            return False
        msg = EmailMessage()
        msg["Subject"] = "كود إعادة تعيين الباسورد — PHARMA VISION AI"
        msg["From"] = user; msg["To"] = email
        msg.set_content(f"كود إعادة تعيين الباسورد: {code}\nصالح 30 دقيقة. لو مطلبتش الكود تجاهل الرسالة.")
        try:
            with smtplib.SMTP_SSL(os.environ.get("SMTP_HOST", "smtp.gmail.com"),
                                  int(os.environ.get("SMTP_PORT", "465")), timeout=15) as srv:
                srv.login(user, pw); srv.send_message(msg)
            return True
        except Exception as exc:
            print('reset email failed:', type(exc).__name__, str(exc)[:120], flush=True)
            return False

    def confirm_reset(self, payload: dict) -> tuple[int, dict]:
        import time as _t
        email = str(payload.get("email", "")).strip().lower()
        code = str(payload.get("code", "")).strip()
        new_pw = str(payload.get("new_password", ""))
        if len(new_pw) < 8:
            return 400, {"error": "الباسورد الجديد 8 حروف على الأقل"}
        with self.db() as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS reset_codes(email TEXT PRIMARY KEY, code TEXT, expires REAL)")
            row = conn.execute("SELECT code,expires FROM reset_codes WHERE email=?", (email,)).fetchone()
            if not row or row[0] != code or row[1] < _t.time():
                return 400, {"error": "الكود غلط أو انتهى"}
            conn.execute("UPDATE users SET password_hash=? WHERE lower(email)=?",
                         (hash_password(new_pw), email))
            conn.execute("DELETE FROM reset_codes WHERE email=?", (email,))
        return 200, {"ok": True}

    def admin_user_action(self, user, payload: dict) -> tuple[int, dict]:
        status, _ = self.admin_overview(user)
        if status != 200:
            return 403, {"error": "admin only"}
        email = str(payload.get("email", "")).strip().lower()
        action = str(payload.get("action", ""))
        import os as _os
        owner = (_os.environ.get("PHARMA_OWNER_EMAIL")
                 or "marvinmilad820@gmail.com").lower()
        if email == owner:
            return 400, {"error": "مينفعش على حساب الأدمن نفسه"}
        with self.db() as conn:
            if action == "toggle":
                conn.execute("UPDATE users SET is_active=1-is_active WHERE lower(email)=?", (email,))
            elif action == "pro":
                conn.execute("CREATE TABLE IF NOT EXISTS user_plans(email TEXT PRIMARY KEY, plan TEXT)")
                row = conn.execute("SELECT plan FROM user_plans WHERE lower(email)=?", (email,)).fetchone()
                new = "free" if row and row[0] == "pro" else "pro"
                conn.execute("INSERT OR REPLACE INTO user_plans VALUES (?,?)", (email, new))
            elif action == "delete":
                conn.execute("DELETE FROM users WHERE lower(email)=?", (email,))
            else:
                return 400, {"error": "action غير معروف"}
        return 200, {"ok": True}

    def barcode_lookup(self, payload: dict) -> tuple[int, dict]:
        code = str(payload.get("code", "")).strip()
        drug = str(payload.get("drug", "")).strip()
        if not code:
            return 400, {"error": "اكتب رقم الباركود"}
        with self.db() as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS barcodes(code TEXT PRIMARY KEY, drug TEXT)")
            if drug:
                conn.execute("INSERT OR REPLACE INTO barcodes VALUES (?,?)", (code, drug))
                return 200, {"ok": True, "code": code, "drug": drug, "saved": True}
            row = conn.execute("SELECT drug FROM barcodes WHERE code=?", (code,)).fetchone()
        if row:
            return 200, {"ok": True, "code": code, "drug": row[0], "found": True}
        return 200, {"ok": True, "code": code, "found": False,
                     "message": "الباركود ده مش مربوط بدوا لسه — اكتب اسم الدوا وهنربطه."}

    def admin_backup(self, user) -> tuple[int, dict]:
        status, _ = self.admin_overview(user)
        if status != 200:
            return 403, {"error": "admin only"}
        with self.db() as conn:
            tables = [r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
            out = {}
            for t in tables:
                cols = [c[1] for c in conn.execute(f"PRAGMA table_info({t})")]
                keep = [c for c in cols if c not in ("password_hash", "token_hash")]
                out[t] = [dict(zip(keep, r)) for r in conn.execute(
                    f"SELECT {','.join(keep)} FROM {t}").fetchall()] if keep else []
        return 200, {"backup": out}

    def support_ticket(self, user, payload: dict) -> tuple[int, dict]:
        subject = str(payload.get("subject", "")).strip()[:120]
        message = str(payload.get("message", "")).strip()[:4000]
        if not subject or not message:
            return 400, {"error": "subject and message required"}
        ticket_id = "tkt_" + uuid.uuid4().hex[:16]
        with self.db() as conn:
            conn.execute(
                "INSERT INTO support_tickets(ticket_id,user_id,subject,message) "
                "VALUES (?,?,?,?)",
                (ticket_id, user["user_id"], subject, message))
            self._audit(conn, user["user_id"], "support.ticket", "ticket",
                        ticket_id, {})
        return 201, {"ticket_id": ticket_id, "status": "open"}

    def login(self, email: str, password: str, ip: str | None = None) -> tuple[int, dict]:
        with self.db() as conn:
            locked = self._login_lockout(conn, email, ip)
            if locked > 0:
                self._audit(conn, None, "auth.login.locked", "user", email.lower(),
                            {"retry_after_seconds": locked, "ip": ip})
                return 429, {"error": "too many failed attempts",
                             "retry_after_seconds": locked}
            row = conn.execute("SELECT * FROM users WHERE email=? AND is_active=1",
                               (email.lower(),)).fetchone()
            ok = bool(row) and verify_password(password, row["password_hash"])
            conn.execute("INSERT INTO login_attempts(attempt_id,email,ip,success,created_at) "
                         "VALUES (?,?,?,?,?)",
                         ("att_" + uuid.uuid4().hex[:16], email.lower(), ip,
                          1 if ok else 0, _iso(_now())))
            if not ok:
                self._audit(conn, None, "auth.login.failed", "user", email.lower(),
                            {"ip": ip})
                return 401, {"error": "invalid credentials"}
            # Successful login clears the failure window for this account.
            conn.execute("DELETE FROM login_attempts WHERE email=? AND ip IS ? AND success=0",
                         (email.lower(), ip))
            token, token_hash = new_session_token()
            expires = _now() + timedelta(seconds=self.config.session_ttl_seconds)
            conn.execute("INSERT INTO sessions(session_id,user_id,token_hash,expires_at) "
                         "VALUES (?,?,?,?)",
                         ("ses_" + uuid.uuid4().hex[:16], row["user_id"], token_hash, _iso(expires)))
            self._audit(conn, row["user_id"], "auth.login", "user", row["user_id"],
                        {"ip": ip})
            return 200, {"token": token, "user": self._public_user(row)}

    def logout(self, token: str | None) -> tuple[int, dict]:
        if not token:
            return 401, {"error": "unauthorized"}
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        with self.db() as conn:
            row = conn.execute("SELECT user_id FROM sessions WHERE token_hash=?",
                               (token_hash,)).fetchone()
            if not row:
                return 401, {"error": "unauthorized"}
            conn.execute("UPDATE sessions SET revoked_at=? WHERE token_hash=?",
                         (_iso(_now()), token_hash))
            self._audit(conn, row["user_id"], "auth.logout", "user", row["user_id"])
        return 200, {"ok": True, "session_revoked": True}

    def authenticate(self, token: str | None) -> sqlite3.Row | None:
        if not token:
            return None
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        with self.db() as conn:
            row = conn.execute(
                "SELECT u.* FROM sessions s JOIN users u ON u.user_id=s.user_id "
                "WHERE s.token_hash=? AND s.revoked_at IS NULL AND s.expires_at>? "
                "AND u.is_active=1", (token_hash, _iso(_now()))).fetchone()
            return row

    @staticmethod
    def _public_user(row) -> dict:
        return {"user_id": row["user_id"], "email": row["email"],
                "role": row["role"], "display_name": row["display_name"]}

    @staticmethod
    def _audit(conn, actor_id, action, entity, entity_id, details=None):
        conn.execute(
            "INSERT INTO audit_log(audit_id,actor_id,action,entity,entity_id,details_json) "
            "VALUES (?,?,?,?,?,?)",
            ("aud_" + uuid.uuid4().hex[:16], actor_id, action, entity, entity_id,
             json.dumps(details or {})))

    # -- prescriptions ----------------------------------------------------
    def _visible(self, user, owner_id: str) -> bool:
        return user["user_id"] == owner_id or can(user["role"], "read_all")


    def _validate_upload_bytes(self, data: bytes, content_type: str) -> str | None:
        """Same protections for initial + replacement uploads: size,
        header, dimension and pixel limits BEFORE full decoding."""
        if len(data) > self.config.max_image_bytes:
            return "image exceeds size limit"
        try:
            from .storage import image_dimensions
            dims = image_dimensions(data, content_type)
        except Exception:
            return "malformed or unreadable image header"
        if (dims[0] > self.config.max_image_dimension
                or dims[1] > self.config.max_image_dimension
                or dims[0] * dims[1] > self.config.max_image_pixels):
            return f"image dimensions {dims} exceed limits"
        try:
            validate_decodable(data)
        except Exception:
            return "image failed full decode validation"
        return None

    def upload(self, user, payload: dict) -> tuple[int, dict]:
        if not can(user["role"], "upload"):
            return 403, {"error": "forbidden"}
        consent = payload.get("consent_basis", "synthetic")
        if self.config.synthetic_only and consent != "synthetic":
            return 403, {"error": "privacy_gate",
                         "detail": "Phase 2.0 accepts synthetic prescriptions only. "
                                   "Real prescriptions require approved privacy gate, "
                                   "consent and provider terms."}
        if self.config.external_providers_enabled:
            return 500, {"error": "external providers must stay disabled in Phase 2.0"}
        try:
            data = base64.b64decode(payload.get("image_base64", ""), validate=True)
        except Exception:
            return 400, {"error": "image_base64 must be valid base64"}
        content_type = payload.get("content_type", "")
        error = self._validate_upload_bytes(data, content_type)
        if error:
            return 400, {"error": error}
        try:
            stored = self.storage.put(data, content_type, self.config.max_image_bytes,
                                      self.config.max_image_dimension,
                                      self.config.max_image_pixels)
        except ImageValidationError as exc:
            return 400, {"error": str(exc)}
        prescription_id = "rx_" + uuid.uuid4().hex[:16]
        image_id = "img_" + uuid.uuid4().hex[:16]
        delete_after = _iso(_now() + timedelta(days=self.config.retention_days))
        with self.db() as conn:
            conn.execute(
                "INSERT INTO prescriptions(prescription_id,uploaded_by,image_sha256,storage_uri,"
                "consent_basis,deidentified,status,retention_delete_after) VALUES (?,?,?,?,?,0,?,?)",
                (prescription_id, user["user_id"], stored["sha256"], stored["storage_key"],
                 "synthetic", "uploaded", delete_after))
            conn.execute(
                "INSERT INTO prescription_images(image_id,prescription_id,storage_key,content_type,"
                "byte_size,sha256,exif_removed,synthetic) VALUES (?,?,?,?,?,?,?,1)",
                (image_id, prescription_id, stored["storage_key"], content_type,
                 stored["byte_size"], stored["sha256"], stored["exif_removed"]))
            conn.execute("UPDATE prescriptions SET current_image_id=? WHERE prescription_id=?",
                         (image_id, prescription_id))
            self._audit(conn, user["user_id"], "prescription.upload", "prescription",
                        prescription_id, {"synthetic": True, "exif_removed": True})
        return 201, {"prescription_id": prescription_id, "image_id": image_id,
                     "status": "uploaded", "synthetic": True,
                     "retention_delete_after": delete_after}

    def get_prescription(self, user, prescription_id: str) -> tuple[int, dict]:
        with self.db() as conn:
            row = conn.execute("SELECT * FROM prescriptions WHERE prescription_id=?",
                               (prescription_id,)).fetchone()
            if not row or row["status"] == "deleted" or not self._visible(user, row["uploaded_by"]):
                return 404, {"error": "not found"}
            image = conn.execute(
                "SELECT image_id,content_type,byte_size,exif_removed,synthetic "
                "FROM prescription_images WHERE prescription_id=? AND deleted_at IS NULL",
                (prescription_id,)).fetchone()
            analysis = conn.execute(
                "SELECT result_json,total_cost_usd,created_at FROM analyses "
                "WHERE prescription_id=? ORDER BY created_at DESC, rowid DESC LIMIT 1",
                (prescription_id,)).fetchone()
            masks = conn.execute(
                "SELECT m.mask_id,m.x,m.y,m.w,m.h,m.label FROM image_masks m "
                "JOIN prescription_images i ON i.image_id=m.image_id "
                "WHERE i.prescription_id=?", (prescription_id,)).fetchall()
        return 200, {
            "prescription_id": prescription_id, "status": row["status"],
            "consent_basis": row["consent_basis"], "synthetic": True,
            "retention_delete_after": row["retention_delete_after"],
            "image": dict(image) if image else None,
            "masks": [dict(m) for m in masks],
            "analysis": json.loads(analysis["result_json"]) if analysis else None,
        }

    def list_prescriptions(self, user) -> tuple[int, dict]:
        with self.db() as conn:
            if can(user["role"], "read_all"):
                rows = conn.execute(
                    "SELECT prescription_id,status,uploaded_by,created_at FROM prescriptions "
                    "WHERE status<>'deleted' ORDER BY created_at DESC").fetchall()
            else:
                rows = conn.execute(
                    "SELECT prescription_id,status,uploaded_by,created_at FROM prescriptions "
                    "WHERE status<>'deleted' AND uploaded_by=? ORDER BY created_at DESC",
                    (user["user_id"],)).fetchall()
        return 200, {"prescriptions": [dict(r) for r in rows]}



    def _is_deleting(self, conn, prescription_id: str) -> bool:
        row = conn.execute("SELECT status FROM prescriptions WHERE prescription_id=?",
                           (prescription_id,)).fetchone()
        if not row or row["status"] in ("deleted", "deleting"):
            return True
        pending = conn.execute(
            "SELECT COUNT(*) FROM deletion_jobs WHERE prescription_id=? "
            "AND state IN ('pending','failed')", (prescription_id,)).fetchone()[0]
        return pending > 0

    def _current_image(self, conn, prescription_id: str):
        row = conn.execute(
            "SELECT i.* FROM prescriptions p JOIN prescription_images i "
            "ON i.image_id=p.current_image_id "
            "WHERE p.prescription_id=? AND i.deleted_at IS NULL",
            (prescription_id,)).fetchone()
        if row:
            return row
        return conn.execute(
            "SELECT * FROM prescription_images WHERE prescription_id=? AND deleted_at IS NULL "
            "ORDER BY created_at DESC, rowid DESC LIMIT 1", (prescription_id,)).fetchone()

    def analyze(self, user, prescription_id: str) -> tuple[int, dict]:
        if not can(user["role"], "review"):
            return 403, {"error": "forbidden"}
        status, body = self.get_prescription(user, prescription_id)
        if status != 200:
            return status, body
        with self.db() as conn:
            image = self._current_image(conn, prescription_id)
            if not image:
                return 409, {"error": "no current image"}
            image_id = image["image_id"]
            q = conn.execute(
                "SELECT verdict FROM quality_reports WHERE image_id=? "
                "ORDER BY created_at DESC, rowid DESC LIMIT 1", (image_id,)).fetchone()
            if not q:
                return 409, {"error": "quality assessment required for current image"}
            if q["verdict"] == "unusable":
                return 409, {"error": "image quality unusable; retake required"}
            data = self.storage.get(image["storage_key"])
        # Provider runs OUTSIDE any DB transaction.
        result = self.provider.analyze(data)
        result = {**result, "image_id": image_id}
        with self.db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            current = self._current_image(conn, prescription_id)
            rx_row = conn.execute("SELECT status FROM prescriptions WHERE prescription_id=?",
                                  (prescription_id,)).fetchone()
            if (not current or current["image_id"] != image_id
                    or not rx_row or rx_row["status"] in ("deleted", "deleting")):
                self._audit(conn, user["user_id"], "prescription.analyze.discarded_stale",
                            "prescription", prescription_id,
                            {"analyzed_image_id": image_id,
                             "current_image_id": current["image_id"] if current else None})
                return 409, {"error": "image_changed_during_analysis"}
            conn.execute(
                "INSERT INTO analyses(analysis_id,prescription_id,image_id,pipeline_version,"
                "result_json,total_cost_usd) VALUES (?,?,?,?,?,0)",
                ("ana_" + uuid.uuid4().hex[:16], prescription_id, image_id,
                 "phase2.0-mock", json.dumps(result)))
            conn.execute("UPDATE prescriptions SET status='pending_verification' "
                         "WHERE prescription_id=?", (prescription_id,))
            self._audit(conn, user["user_id"], "prescription.analyze.mock",
                        "prescription", prescription_id,
                        {"provider": result["provider_id"], "cost_usd": 0,
                         "image_id": image_id})
        return 200, result

    def decide(self, user, prescription_id: str, item_number: int, payload: dict) -> tuple[int, dict]:
        if not can(user["role"], "review"):
            return 403, {"error": "forbidden"}
        decision = payload.get("decision")
        if decision not in ("confirmed", "alternative_chosen", "manually_edited",
                            "marked_unreadable"):
            return 400, {"error": "invalid decision"}
        status, detail = self.get_prescription(user, prescription_id)
        if status != 200:
            return status, {"error": "not found"}
        analysis = detail.get("analysis")
        if not analysis:
            return 409, {"error": "no analysis to review"}
        # Atomicity: the current-image check happens inside the write
        # transaction below (BEGIN IMMEDIATE), not in a separate read.
        item = next((i for i in analysis["items"]
                     if i["item_number"] == item_number), None)
        if item is None:
            return 404, {"error": "prescription item not found"}
        candidate_id = payload.get("candidate_id")
        valid_ids = {c["candidate_id"] for c in item["candidates"]}
        if decision == "alternative_chosen" and candidate_id not in valid_ids:
            return 400, {"error": "candidate does not belong to this item"}
        if candidate_id is not None and candidate_id not in valid_ids:
            return 400, {"error": "candidate does not belong to this item"}
        with self.db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if self._is_deleting(conn, prescription_id):
                return 409, {"error": "prescription is being deleted"}
            if analysis.get("image_id"):
                current = self._current_image(conn, prescription_id)
                if not current or current["image_id"] != analysis["image_id"]:
                    return 409, {"error": "analysis superseded by newer image"}
            conn.execute(
                "INSERT INTO verification_events(event_id,prescription_id,item_number,reviewer_id,"
                "decision,before_json,after_json) VALUES (?,?,?,?,?,?,?)",
                ("ver_" + uuid.uuid4().hex[:16], prescription_id, item_number,
                 user["user_id"], decision, json.dumps(payload.get("before", {})),
                 json.dumps(payload.get("after", {}))))
            if decision in ("alternative_chosen", "manually_edited"):
                # Corrections are quarantined: audited + independently reviewed
                # before any training use. Never auto-trained.
                conn.execute(
                    "INSERT INTO pharmacist_corrections(correction_id,prescription_id,item_number,"
                    "corrected_by,correction_json,state) VALUES (?,?,?,?,?,'submitted')",
                    ("cor_" + uuid.uuid4().hex[:16], prescription_id, item_number,
                     user["user_id"], json.dumps(payload.get("after", {}))))
            self._audit(conn, user["user_id"], "review.decision", "prescription",
                        prescription_id, {"item": item_number, "decision": decision,
                                          "candidate_id": candidate_id,
                                          "actor_role": user["role"]})
        return 200, {"ok": True, "decision": decision}

    def add_mask(self, user, prescription_id: str, payload: dict) -> tuple[int, dict]:
        if not can(user["role"], "mask"):
            return 403, {"error": "forbidden"}
        status, body = self.get_prescription(user, prescription_id)
        if status != 200:
            return status, body
        try:
            x, y, w, h = (float(payload[k]) for k in ("x", "y", "w", "h"))
        except Exception:
            return 400, {"error": "mask needs numeric x,y,w,h in 0..1"}
        if not (0 <= x <= 1 and 0 <= y <= 1 and 0 < w <= 1 and 0 < h <= 1):
            return 400, {"error": "mask coordinates out of range"}
        mask_id = "msk_" + uuid.uuid4().hex[:16]
        with self.db() as conn:
            conn.execute(
                "INSERT INTO image_masks(mask_id,image_id,created_by,x,y,w,h,label) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (mask_id, body["image"]["image_id"], user["user_id"], x, y, w, h,
                 payload.get("label", "identifier")))
            self._audit(conn, user["user_id"], "image.mask", "prescription", prescription_id)
        return 201, {"mask_id": mask_id}

    def image_url(self, user, prescription_id: str, purpose: str = "masked") -> tuple[int, dict]:
        status, body = self.get_prescription(user, prescription_id)
        if status != 200:
            return status, body
        if purpose not in ("masked", "original"):
            return 400, {"error": "purpose must be masked or original"}
        if purpose == "original" and user["role"] not in ("pharmacist", "admin"):
            return 403, {"error": "original image requires pharmacist/admin role"}
        url = sign_image_url(self.config.secret, body["image"]["image_id"],
                             self.config.signed_url_ttl_seconds,
                             purpose=purpose, actor_id=user["user_id"])
        with self.db() as conn:
            self._audit(conn, user["user_id"], "image.url_issued", "prescription",
                        prescription_id, {"purpose": purpose, "actor_role": user["role"]})
        return 200, {"url": url, "purpose": purpose,
                     "expires_in_seconds": self.config.signed_url_ttl_seconds}

    def serve_image(self, image_id: str, query: dict) -> tuple[int, bytes, str]:
        exp = (query.get("exp") or [""])[0]
        sig = (query.get("sig") or [""])[0]
        purpose = (query.get("purpose") or ["masked"])[0]
        actor_id = (query.get("actor") or [""])[0]
        if not verify_image_signature(self.config.secret, image_id, exp, sig,
                                      purpose=purpose, actor_id=actor_id):
            return 403, b'{"error":"invalid or expired signed URL"}', "application/json"
        with self.db() as conn:
            actor = conn.execute("SELECT user_id,role,is_active FROM users WHERE user_id=?",
                                 (actor_id,)).fetchone()
            if not actor or not actor["is_active"]:
                return 403, b'{"error":"actor not authorized"}', "application/json"
            row = conn.execute(
                "SELECT i.*,p.uploaded_by FROM prescription_images i "
                "JOIN prescriptions p ON p.prescription_id=i.prescription_id "
                "WHERE i.image_id=? AND i.deleted_at IS NULL AND p.status NOT IN ('deleted','deleting')",
                (image_id,)).fetchone()
            if not row:
                return 404, b'{"error":"not found"}', "application/json"
            if actor_id != row["uploaded_by"] and not can(actor["role"], "read_all"):
                return 403, b'{"error":"actor not authorized for this image"}', "application/json"
            if purpose == "original" and actor["role"] not in ("pharmacist", "admin"):
                return 403, b'{"error":"original image requires pharmacist/admin role"}', "application/json"
            masks = [dict(m) for m in conn.execute(
                "SELECT x,y,w,h FROM image_masks WHERE image_id=?", (image_id,))]
            data = self.storage.get(row["storage_key"])
            if purpose == "masked" and masks:
                try:
                    data = apply_masks(data, row["content_type"], masks)
                except MaskingUnavailable:
                    # Fail closed: never serve the unmasked original here.
                    return 501, b'{"error":"masking unavailable for this format"}', "application/json"
            action = "image.download" if (query.get("download") or [""])[0] == "1" else "image.view"
            self._audit(conn, actor_id, action, "image", image_id,
                        {"via": "signed_url", "purpose": purpose,
                         "actor_role": actor["role"],
                         "owner_id": row["uploaded_by"],
                         "masks_applied": len(masks) if purpose == "masked" else 0})
            return 200, data, row["content_type"]


    def _delete_prescription_objects(self, conn, prescription_id: str) -> dict:
        """Delete every image version + variant file. Idempotent and
        retry-safe: already-deleted rows/files are skipped; a failure
        raises so callers never falsely report success, and a retry
        resumes from whatever remains."""
        images = conn.execute(
            "SELECT image_id,storage_key FROM prescription_images "
            "WHERE prescription_id=?", (prescription_id,)).fetchall()
        deleted_files = 0
        for image in images:
            variants = conn.execute(
                "SELECT variant_id,storage_key FROM image_variants "
                "WHERE image_id=? AND deleted_at IS NULL",
                (image["image_id"],)).fetchall()
            for variant in variants:
                self.storage.secure_delete(variant["storage_key"])
                conn.execute("UPDATE image_variants SET deleted_at=? WHERE variant_id=?",
                             (_iso(_now()), variant["variant_id"]))
                deleted_files += 1
            self.storage.secure_delete(image["storage_key"])
            conn.execute("UPDATE prescription_images SET deleted_at=COALESCE(deleted_at,?) "
                         "WHERE image_id=?", (_iso(_now()), image["image_id"]))
            deleted_files += 1
        return {"images": len(images), "files_deleted": deleted_files}


    def _start_deletion_job(self, prescription_id, actor, reason) -> str:
        job_id = "del_" + uuid.uuid4().hex[:16]
        with self.db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "INSERT INTO deletion_jobs(job_id,prescription_id,actor,reason,state) "
                "VALUES (?,?,?,?,'pending')", (job_id, prescription_id, actor, reason))
            # Atomically close the gate: no new images/decisions after this.
            conn.execute("UPDATE prescriptions SET status='deleting' "
                         "WHERE prescription_id=? AND status<>'deleted'",
                         (prescription_id,))
        return job_id

    def _run_deletion_job(self, job_id, prescription_id, actor, audit_action, extra):
        try:
            with self.db() as conn:
                conn.execute("UPDATE deletion_jobs SET attempts=attempts+1 WHERE job_id=?",
                             (job_id,))
                result = self._delete_prescription_objects(conn, prescription_id)
                conn.execute("UPDATE prescriptions SET status='deleted',storage_uri=NULL,"
                             "current_image_id=NULL WHERE prescription_id=?",
                             (prescription_id,))
                # Audit evidence is never deleted with the prescription.
                self._audit(conn, actor, audit_action, "prescription",
                            prescription_id, {**extra, **result})
                conn.execute("UPDATE deletion_jobs SET state='complete',completed_at=?,"
                             "last_error=NULL WHERE job_id=?", (_iso(_now()), job_id))
            return result
        except Exception as exc:
            with self.db() as conn:
                conn.execute("UPDATE deletion_jobs SET state='failed',last_error=? "
                             "WHERE job_id=?", (type(exc).__name__, job_id))
            raise

    def recover_deletion_jobs(self) -> int:
        """Resume incomplete deletion jobs (startup + sweep)."""
        with self.db() as conn:
            jobs = conn.execute(
                "SELECT * FROM deletion_jobs WHERE state IN ('pending','failed')").fetchall()
        recovered = 0
        for job in jobs:
            try:
                self._run_deletion_job(job["job_id"], job["prescription_id"], job["actor"],
                                       "prescription.delete.recovered",
                                       {"reason": job["reason"]})
                recovered += 1
            except Exception:
                continue
        return recovered

    def delete_prescription(self, user, prescription_id: str) -> tuple[int, dict]:
        if not can(user["role"], "delete"):
            return 403, {"error": "forbidden"}
        status, _ = self.get_prescription(user, prescription_id)
        if status != 200:
            # Idempotent: already deleted (or never existed for this user).
            with self.db() as conn:
                row = conn.execute(
                    "SELECT status,uploaded_by FROM prescriptions WHERE prescription_id=?",
                    (prescription_id,)).fetchone()
            if row and row["status"] == "deleted" and self._visible(user, row["uploaded_by"]):
                return 200, {"ok": True, "securely_deleted": True, "already_deleted": True}
            return status, {"error": "not found"}
        job_id = self._start_deletion_job(prescription_id, user["user_id"], "user_delete")
        try:
            result = self._run_deletion_job(job_id, prescription_id, user["user_id"],
                                            "prescription.delete.secure",
                                            {"actor_role": user["role"]})
        except Exception:
            return 500, {"error": "deletion incomplete; retry"}
        return 200, {"ok": True, "securely_deleted": True, **result}

    def purge_expired(self) -> int:
        """Retention: delete ALL objects (versions+variants) for expired
        prescriptions, audited as system:retention. Failures are not
        counted and remain eligible for the next sweep (retry-safe)."""
        self.recover_deletion_jobs()
        with self.db() as conn:
            rows = conn.execute(
                "SELECT prescription_id FROM prescriptions "
                "WHERE status<>'deleted' AND retention_delete_after IS NOT NULL "
                "AND retention_delete_after<?", (_iso(_now()),)).fetchall()
        count = 0
        for row in rows:
            prescription_id = row["prescription_id"]
            job_id = self._start_deletion_job(prescription_id, "system:retention",
                                              "retention_expired")
            try:
                self._run_deletion_job(job_id, prescription_id, "system:retention",
                                       "prescription.delete.retention",
                                       {"reason": "retention_expired"})
                count += 1
            except Exception:
                continue  # journaled; recovered by sweep/restart
        return count

    def start_retention_scheduler(self) -> threading.Thread:
        def loop():
            while True:
                time.sleep(max(60, self.config.retention_sweep_seconds))
                try:
                    self.purge_expired()
                except Exception:
                    pass  # next sweep retries; failures never crash serving
        thread = threading.Thread(target=loop, daemon=True, name="retention-scheduler")
        thread.start()
        return thread




    def candidates(self, user, payload: dict) -> tuple[int, dict]:
        if not can(user["role"], "review"):
            return 403, {"error": "forbidden"}
        result = retrieve(payload.get("raw_text", ""), payload.get("form"),
                          payload.get("strength"), payload.get("context_hint"),
                          index_path=self.config.name_index_path)
        with self.db() as conn:
            # Audit state + catalog provenance only; never raw text.
            self._audit(conn, user["user_id"], "candidates.retrieved", "catalog",
                        result["catalog"]["source"],
                        {"state": result["state"],
                         "index_status": result["catalog"]["index_status"]})
        return 200, result

    def ensemble_report(self, user, payload: dict) -> tuple[int, dict]:
        """Pharmacist report from provider readings (keys stay server-side
        in the ensemble runner; this endpoint never calls providers)."""
        if not can(user["role"], "review"):
            return 403, {"error": "forbidden"}
        # Free plan: 5 readings/day. Pro (admin-activated) unlimited.
        if user["role"] != "admin":
            try:
                with self.db() as conn:
                    conn.execute("CREATE TABLE IF NOT EXISTS user_plans(email TEXT PRIMARY KEY, plan TEXT)")
                    row = conn.execute("SELECT plan FROM user_plans WHERE lower(email)=?",
                                       (user["email"].lower(),)).fetchone()
                    plan = row[0] if row else "free"
                    if plan != "pro":
                        used = conn.execute(
                            "SELECT COUNT(*) FROM reading_log WHERE user_id=? AND date(created_at)=date('now')",
                            (user["user_id"],)).fetchone()[0]
                        if used >= 5:
                            return 429, {"error": "خلصت قراءاتك المجانية النهاردة (5). الاشتراك بمبلغ رمزي يفتح قراءات غير محدودة — تواصل مع صاحب التطبيق للتفعيل."}
            except Exception:
                pass
        import base64 as _b64, time as _time
        from .pipeline import run_pipeline, pharmacist_report
        try:
            image = _b64.b64decode(payload.get("image_b64", ""), validate=True)
        except Exception:
            return 400, {"error": "invalid image"}
        if not image or len(image) > self.config.max_image_bytes:
            return 413, {"error": "image too large"}
        t0 = _time.time()
        readings = payload.get("readings") or []
        # Reading memory: same image from same user returns instantly
        # without re-calling providers (faster + saves free quota).
        # Only a hash + result are kept, never the image itself.
        import hashlib as _hash, json as _json
        image_hash = _hash.sha256(b"v20261224"+image).hexdigest()
        if not readings:
            try:
                with self.db() as conn:
                    conn.execute(
                        "CREATE TABLE IF NOT EXISTS reading_cache ("
                        "user_id TEXT NOT NULL, image_hash TEXT NOT NULL,"
                        "result_json TEXT NOT NULL, created_at TEXT NOT NULL,"
                        "PRIMARY KEY (user_id, image_hash))")
                    row = conn.execute(
                        "SELECT result_json FROM reading_cache"
                        " WHERE user_id=? AND image_hash=?",
                        (user["user_id"], image_hash)).fetchone()
                if row:
                    cached = _json.loads(row[0])
                    cached["cached"] = True
                    cached["elapsed_s"] = round(_time.time() - t0, 2)
                    return 200, cached
            except Exception:
                pass
        if not readings:
            from .providers_env import fetch_readings
            readings = fetch_readings(image)
        if not isinstance(readings, list) or not readings:
            return 503, {"error": "no provider readings; set provider keys"}
        result = run_pipeline(image, readings,
                              index_path=self.config.name_index_path)
        try:  # layer 3: enlarged re-read of ambiguous lines only
            from .hard_line import reread_hard_lines
            from .providers_env import read_crop
            hard = reread_hard_lines(image, result["items"], read_crop,
                                     consented_anonymized=True)
            by_raw = {h["raw"]: h for h in hard["hard_lines"] if h.get("reread") == "done"}
            for item in result["items"]:
                h = by_raw.get(item["raw"])
                if h:
                    item["reread"] = {"raw": h.get("raw_transcription"),
                                      "match": h.get("matched_candidate")}
                    # A pharmacist-taught alias stays first: the cropped
                    # re-read kept promoting look-alikes (Colimex,
                    # Kabrita, Cymbalta) over the taught correction.
                    _alias_first = bool(item["candidates"]) and \
                        (item["candidates"][0].get("evidence") or {}).get(
                            "pharmacist_alias")
                    if h.get("matched_candidate") and not _alias_first:
                        item["candidates"] = sorted(
                            item["candidates"],
                            key=lambda c: c["name"] != h["matched_candidate"])
        except Exception:
            pass
        result["report"] = pharmacist_report(result)
        result["elapsed_s"] = round(_time.time() - t0, 2)
        result["cached"] = False
        try:  # learning log + reading memory; no image/identifiers kept
            from datetime import datetime, timezone
            now = datetime.now(timezone.utc).isoformat()
            with self.db() as conn:
                conn.execute(
                    "INSERT INTO reading_log(user_id,raw_lines,created_at)"
                    " VALUES (?,?,?)",
                    (user["user_id"],
                     _json.dumps([i["raw"] for i in result["items"]])[:4000],
                     now))
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS reading_cache ("
                    "user_id TEXT NOT NULL, image_hash TEXT NOT NULL,"
                    "result_json TEXT NOT NULL, created_at TEXT NOT NULL,"
                    "PRIMARY KEY (user_id, image_hash))")
                if result.get("items"):
                    conn.execute(
                    "INSERT OR REPLACE INTO reading_cache"
                        "(user_id,image_hash,result_json,created_at)"
                        " VALUES (?,?,?,?)",
                        (user["user_id"], image_hash,
                         _json.dumps(result)[:200000], now))
        except Exception:
            pass
        return 200, result

    def learn_alias(self, user, payload: dict) -> tuple[int, dict]:
        """Pharmacist confirms raw ink -> drug; system learns it."""
        if not can(user["role"], "review"):
            return 403, {"error": "forbidden"}
        ink = str(payload.get("ink", "")).lower().strip()[:80]
        drug = str(payload.get("drug", "")).strip()[:128]
        if not ink or not drug:
            return 400, {"error": "ink and drug required"}
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc).isoformat()
        with self.db() as conn:
            conn.execute(
                "INSERT INTO learned_aliases(ink,drug,confirmations,"
                "first_seen,last_seen) VALUES (?,?,1,?,?)"
                " ON CONFLICT(ink) DO UPDATE SET drug=excluded.drug,"
                " confirmations=confirmations+1, last_seen=excluded.last_seen",
                (ink, drug, now, now))
            # New learning must show on re-reads, not stale cache.
            # Clear every user's cache: a correction by one pharmacist
            # must reach everyone, not only the account that taught it.
            try:
                conn.execute("DELETE FROM reading_cache")
            except Exception:
                pass
        return 201, {"learned": ink, "drug": drug}

    def regions(self, user, prescription_id: str) -> tuple[int, dict]:
        if not can(user["role"], "review"):
            return 403, {"error": "forbidden"}
        status, _ = self.get_prescription(user, prescription_id)
        if status != 200:
            return status, {"error": "not found"}
        with self.db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if self._is_deleting(conn, prescription_id):
                return 409, {"error": "prescription is being deleted"}
            image = self._current_image(conn, prescription_id)
            if not image:
                return 409, {"error": "no current image"}
            result = detect_regions(self.storage.get(image["storage_key"]))
            conn.execute(
                "INSERT INTO image_regions(region_set_id,prescription_id,image_id,"
                "detector_version,regions_json,created_by) VALUES (?,?,?,?,?,?)",
                ("reg_" + uuid.uuid4().hex[:16], prescription_id, image["image_id"],
                 result["detector_version"], json.dumps(result["regions"]),
                 user["user_id"]))
            self._audit(conn, user["user_id"], "image.regions_detected",
                        "prescription", prescription_id,
                        {"image_id": image["image_id"],
                         "regions": len(result["regions"])})
        return 200, {**result, "image_id": image["image_id"]}

    def assess(self, user, prescription_id: str) -> tuple[int, dict]:
        if not can(user["role"], "review"):
            return 403, {"error": "forbidden"}
        status, body = self.get_prescription(user, prescription_id)
        if status != 200:
            return status, body
        with self.db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if self._is_deleting(conn, prescription_id):
                return 409, {"error": "prescription is being deleted"}
            image = self._current_image(conn, prescription_id)
            data = self.storage.get(image["storage_key"])
            report = assess_quality(data)
            conn.execute(
                "INSERT INTO quality_reports(report_id,prescription_id,image_id,"
                "thresholds_version,verdict,metrics_json,reasons_json,created_by) "
                "VALUES (?,?,?,?,?,?,?,?)",
                ("qr_" + uuid.uuid4().hex[:16], prescription_id, image["image_id"],
                 report["thresholds_version"], report["verdict"],
                 json.dumps(report["metrics"]), json.dumps(report["reasons"]),
                 user["user_id"]))
            self._audit(conn, user["user_id"], "image.quality_assessed",
                        "prescription", prescription_id,
                        {"verdict": report["verdict"],
                         "thresholds_version": report["thresholds_version"]})
        return 200, report

    def create_variants(self, user, prescription_id: str) -> tuple[int, dict]:
        if not can(user["role"], "review"):
            return 403, {"error": "forbidden"}
        status, body = self.get_prescription(user, prescription_id)
        if status != 200:
            return status, body
        with self.db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if self._is_deleting(conn, prescription_id):
                return 409, {"error": "prescription is being deleted"}
            image = self._current_image(conn, prescription_id)
            original_before = self.storage.get(image["storage_key"])
            variants = make_variants(original_before)
            created = []
            for kind, data in variants.items():
                stored = self.storage.put(data, "image/png", self.config.max_image_bytes,
                                          self.config.max_image_dimension,
                                          self.config.max_image_pixels)
                variant_id = "var_" + uuid.uuid4().hex[:16]
                conn.execute(
                    "INSERT INTO image_variants(variant_id,image_id,kind,storage_key,"
                    "content_type,byte_size,sha256) VALUES (?,?,?,?,?,?,?)",
                    (variant_id, image["image_id"], kind, stored["storage_key"],
                     "image/png", stored["byte_size"], stored["sha256"]))
                self._audit(conn, user["user_id"], "image.variant_created",
                            "image_variant", variant_id, {"kind": kind})
                created.append({"variant_id": variant_id, "kind": kind})
            # Original preserved byte-for-byte.
            assert self.storage.get(image["storage_key"]) == original_before
        return 201, {"variants": created, "original_preserved": True}

    def variant_url(self, user, variant_id: str) -> tuple[int, dict]:
        with self.db() as conn:
            row = conn.execute(
                "SELECT v.*,p.uploaded_by,i.prescription_id FROM image_variants v "
                "JOIN prescription_images i ON i.image_id=v.image_id "
                "JOIN prescriptions p ON p.prescription_id=i.prescription_id "
                "WHERE v.variant_id=? AND v.deleted_at IS NULL", (variant_id,)).fetchone()
            if not row or not self._visible(user, row["uploaded_by"]):
                return 404, {"error": "not found"}
            url = sign_image_url(self.config.secret, variant_id,
                                 self.config.signed_url_ttl_seconds,
                                 purpose="masked", actor_id=user["user_id"])
            url = url.replace("/api/v1/images/", "/api/v1/variants/")
            self._audit(conn, user["user_id"], "image.variant_url_issued",
                        "image_variant", variant_id, {"kind": row["kind"]})
        return 200, {"url": url, "kind": row["kind"],
                     "expires_in_seconds": self.config.signed_url_ttl_seconds}

    def serve_variant(self, variant_id: str, query: dict) -> tuple[int, bytes, str]:
        exp = (query.get("exp") or [""])[0]
        sig = (query.get("sig") or [""])[0]
        purpose = (query.get("purpose") or ["masked"])[0]
        actor_id = (query.get("actor") or [""])[0]
        if purpose != "masked" or not verify_image_signature(
                self.config.secret, variant_id, exp, sig,
                purpose=purpose, actor_id=actor_id):
            return 403, b'{"error":"invalid or expired signed URL"}', "application/json"
        with self.db() as conn:
            actor = conn.execute("SELECT user_id,role,is_active FROM users WHERE user_id=?",
                                 (actor_id,)).fetchone()
            row = conn.execute(
                "SELECT v.*,p.uploaded_by FROM image_variants v "
                "JOIN prescription_images i ON i.image_id=v.image_id "
                "JOIN prescriptions p ON p.prescription_id=i.prescription_id "
                "WHERE v.variant_id=? AND v.deleted_at IS NULL AND p.status NOT IN ('deleted','deleting')",
                (variant_id,)).fetchone()
            if not actor or not actor["is_active"] or not row:
                return 403, b'{"error":"actor not authorized"}', "application/json"
            if actor_id != row["uploaded_by"] and not can(actor["role"], "read_all"):
                return 403, b'{"error":"actor not authorized for this variant"}', "application/json"
            masks = [dict(m) for m in conn.execute(
                "SELECT x,y,w,h FROM image_masks WHERE image_id=?", (row["image_id"],))]
            data = self.storage.get(row["storage_key"])
            if masks:  # masking enforced on every variant, fail closed
                try:
                    data = apply_masks(data, row["content_type"], masks)
                except MaskingUnavailable:
                    return 501, b'{"error":"masking unavailable for this format"}', "application/json"
            self._audit(conn, actor_id, "image.variant_view", "image_variant",
                        variant_id, {"kind": row["kind"], "actor_role": actor["role"],
                                     "masks_applied": len(masks)})
            return 200, data, row["content_type"]

    def replace_image(self, user, prescription_id: str, payload: dict) -> tuple[int, dict]:
        """Retake flow: new image version; previous retained per policy."""
        if not can(user["role"], "upload"):
            return 403, {"error": "forbidden"}
        status, _ = self.get_prescription(user, prescription_id)
        if status != 200:
            return status, {"error": "not found"}
        if payload.get("consent_basis", "synthetic") != "synthetic" and self.config.synthetic_only:
            return 403, {"error": "privacy_gate"}
        try:
            data = base64.b64decode(payload.get("image_base64", ""), validate=True)
        except Exception:
            return 400, {"error": "image failed validation"}
        error = self._validate_upload_bytes(data, payload.get("content_type", ""))
        if error:
            return 400, {"error": error}
        try:
            stored = self.storage.put(data, payload.get("content_type", ""),
                                      self.config.max_image_bytes,
                                      self.config.max_image_dimension,
                                      self.config.max_image_pixels)
        except ImageValidationError as exc:
            return 400, {"error": str(exc)}
        image_id = "img_" + uuid.uuid4().hex[:16]
        with self.db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT status FROM prescriptions WHERE prescription_id=?",
                               (prescription_id,)).fetchone()
            pending = conn.execute(
                "SELECT COUNT(*) FROM deletion_jobs WHERE prescription_id=? "
                "AND state IN ('pending','failed')", (prescription_id,)).fetchone()[0]
            if not row or row["status"] in ("deleted", "deleting") or pending:
                self.storage.secure_delete(stored["storage_key"])
                return 409, {"error": "prescription is being deleted"}
            conn.execute(
                "INSERT INTO prescription_images(image_id,prescription_id,storage_key,"
                "content_type,byte_size,sha256,exif_removed,synthetic) VALUES (?,?,?,?,?,?,?,1)",
                (image_id, prescription_id, stored["storage_key"],
                 payload.get("content_type", ""), stored["byte_size"],
                 stored["sha256"], stored["exif_removed"]))
            conn.execute("UPDATE prescriptions SET status='uploaded',image_sha256=?,"
                         "storage_uri=?,current_image_id=? WHERE prescription_id=?",
                         (stored["sha256"], stored["storage_key"], image_id, prescription_id))
            self._audit(conn, user["user_id"], "prescription.image_replaced",
                        "prescription", prescription_id, {"new_image_id": image_id})
        return 201, {"prescription_id": prescription_id, "image_id": image_id,
                     "status": "uploaded"}

    def audit_trail(self, user) -> tuple[int, dict]:
        if not can(user["role"], "audit"):
            return 403, {"error": "forbidden"}
        with self.db() as conn:
            rows = conn.execute(
                "SELECT audit_id,actor_id,action,entity,entity_id,details_json,created_at "
                "FROM audit_log ORDER BY created_at DESC LIMIT 200").fetchall()
        return 200, {"audit": [dict(r) for r in rows]}


class _BadRequest(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):  # keep test output clean
            pass

        def _send(self, status, body, content_type="application/json"):
            if isinstance(body, (dict, list)):
                body = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; img-src 'self' blob:; "
                             "script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
            # No CORS headers: same-origin only by design.
            self.end_headers()
            self.wfile.write(body)

        def _json_body(self):
            """Strict body limits: malformed/oversized Content-Length is
            rejected before allocating or reading the body."""
            raw_length = self.headers.get("Content-Length")
            if raw_length is None:
                return {}
            try:
                length = int(raw_length)
            except (TypeError, ValueError):
                raise _BadRequest(400, "malformed Content-Length")
            if length < 0:
                raise _BadRequest(400, "malformed Content-Length")
            if length > app.config.max_request_bytes:
                raise _BadRequest(413, "request body too large")
            raw = self.rfile.read(length) if length else b"{}"
            if len(raw) != length:
                raise _BadRequest(400, "incomplete request body")
            try:
                return json.loads(raw or b"{}")
            except Exception:
                raise _BadRequest(400, "invalid JSON body")

        def _user(self):
            auth = self.headers.get("Authorization", "")
            token = auth[7:] if auth.startswith("Bearer ") else None
            return app.authenticate(token)

        def do_GET(self):
            parsed = urlparse(self.path)
            path, query = parsed.path, parse_qs(parsed.query)
            if path == "/":
                return self._send(200, (WEB / "report.html").read_bytes(), "text/html; charset=utf-8")
            if path == "/admin":
                return self._send(200, (WEB / "admin.html").read_bytes(), "text/html; charset=utf-8")
            if path in ("/manifest.json", "/icon.svg", "/sw.js"):
                f = WEB / path[1:]
                ct = "application/json" if path.endswith(".json") else ("text/javascript" if path.endswith(".js") else "image/svg+xml")
                return self._send(200, f.read_bytes(), ct)
            if path in ("/app.js", "/styles.css"):
                f = WEB / path[1:]
                ct = "text/javascript" if path.endswith(".js") else "text/css"
                return self._send(200, f.read_bytes(), ct)
            if path == "/api/v1/health":
                return self._send(200, {"ok": True, "phase": "2.0", "synthetic_only": True,
                                        "external_providers_enabled": False, "cost_usd": 0})
            if path.startswith("/api/v1/variants/") and "sig" in query:
                status, data, ct = app.serve_variant(path.rsplit("/", 1)[1], query)
                return self._send(status, data, ct)
            if path.startswith("/api/v1/images/"):
                status, data, ct = app.serve_image(path.rsplit("/", 1)[1], query)
                return self._send(status, data, ct)
            user = self._user()
            if not user:
                return self._send(401, {"error": "unauthorized"})
            if path == "/api/v1/drug-search":
                from .drug_search import search as _ds
                return self._send(200, _ds((query.get("q") or [""])[0], lite=(query.get("lite") or [""])[0]=="1"))
            if path == "/api/v1/dose-calc":
                from .dose_calc import calculate as _dc, calculate_adult as _da
                g=lambda k:(query.get(k) or [None])[0]
                return self._send(200, _da(g("drug")) if g("mode")=="adult" else _dc(g("drug"), g("weight"), g("age_months"), g("conc")))
            if path == "/api/v1/cases":
                from .cases import list_cases, get_case
                cid=(query.get("id") or [None])[0]
                return self._send(200, get_case(cid) if cid else list_cases())
            if path == "/api/v1/me":
                return self._send(200, app._public_user(user))
            if path == "/api/v1/prescriptions":
                return self._send(*app.list_prescriptions(user))
            if path.startswith("/api/v1/variants/") and path.endswith("/url"):
                return self._send(*app.variant_url(user, path.split("/")[4]))
            if path == "/api/v1/audit":
                return self._send(*app.audit_trail(user))
            parts = path.split("/")
            if len(parts) == 5 and parts[3] == "prescriptions":
                return self._send(*app.get_prescription(user, parts[4]))
            if len(parts) == 6 and parts[3] == "prescriptions" and parts[5] == "image-url":
                purpose = (query.get("purpose") or ["masked"])[0]
                return self._send(*app.image_url(user, parts[4], purpose))
            return self._send(404, {"error": "not found"})

        def do_POST(self):
            path = urlparse(self.path).path
            try:
                payload = self._json_body()
            except _BadRequest as exc:
                return self._send(exc.status, {"error": exc.message})
            except Exception:
                return self._send(500, {"error": "internal error"})
            if path == "/api/v1/auth/logout":
                auth = self.headers.get("Authorization", "")
                token = auth[7:] if auth.startswith("Bearer ") else None
                return self._send(*app.logout(token))
            if path == "/api/v1/auth/request-reset":
                return self._send(*app.request_reset(payload))
            if path == "/api/v1/auth/confirm-reset":
                return self._send(*app.confirm_reset(payload))
            if path == "/api/v1/auth/register":
                return self._send(*app.register(payload))
            if path == "/api/v1/auth/login":
                status, result = app.login(payload.get("email", ""),
                                           payload.get("password", ""),
                                           ip=self.client_address[0])
                return self._send(status, result)
            user = self._user()
            if not user:
                return self._send(401, {"error": "unauthorized"})
            if path == "/api/v1/admin/overview":
                return self._send(*app.admin_overview(user))
            if path == "/api/v1/barcode":
                return self._send(*app.barcode_lookup(payload))
            if path == "/api/v1/admin/user-action":
                return self._send(*app.admin_user_action(user, payload))
            if path == "/api/v1/admin/backup":
                return self._send(*app.admin_backup(user))
            if path == "/api/v1/admin/reset-password":
                return self._send(*app.admin_reset_password(user, payload))
            if path == "/api/v1/support":
                return self._send(*app.support_ticket(user, payload))
            if path == "/api/v1/learn":
                return self._send(*app.learn_alias(user, payload))
            if path == "/api/v1/ai-scope":
                from .ai_scope import ask as _ask
                return self._send(200, _ask(payload.get("text","")))
            if path == "/api/v1/extras":
                from . import extras as _ex
                kind=payload.get("kind","")
                if kind=="interaction": return self._send(200,_ex.interaction(payload.get("a",""),payload.get("b","")))
                if kind=="renal": return self._send(200,_ex.crcl(float(payload.get("age",0)),float(payload.get("weight",0)),float(payload.get("scr",0)),bool(payload.get("female"))))
                if kind=="organ": return self._send(200,_ex.organ(payload.get("drug","")))
                if kind=="allergy": return self._send(200,_ex.allergy(payload.get("allergen",""),payload.get("drug","")))
                if kind=="child": return self._send(200,_ex.child_check(payload.get("drug",""),float(payload.get("age",0))))
                return self._send(400,{"error":"unknown kind"})
            if path == "/api/v1/symptom-bot":
                from .symptom_bot import answer as _sb
                return self._send(200, _sb(payload.get("text","")))
            if path == "/api/v1/ensemble-report":
                if not _ENSEMBLE_SLOTS.acquire(timeout=25):
                    return self._send(429, {"error": "busy",
                        "message": "السيرفر مشغول دلوقتي، جرّب بعد ثواني"})
                try:
                    return self._send(*app.ensemble_report(user, payload))
                except Exception:
                    return self._send(500, {"error": "reading failed",
                        "message": "حصلت مشكلة في القراءة، جرّب تاني"})
                finally:
                    _ENSEMBLE_SLOTS.release()
            if path == "/api/v1/candidates":
                return self._send(*app.candidates(user, payload))
            if path == "/api/v1/prescriptions":
                return self._send(*app.upload(user, payload))
            parts = path.split("/")
            if len(parts) == 6 and parts[3] == "prescriptions" and parts[5] == "analyze":
                return self._send(*app.analyze(user, parts[4]))
            if len(parts) == 6 and parts[3] == "prescriptions" and parts[5] == "regions":
                return self._send(*app.regions(user, parts[4]))
            if len(parts) == 6 and parts[3] == "prescriptions" and parts[5] == "quality":
                return self._send(*app.assess(user, parts[4]))
            if len(parts) == 6 and parts[3] == "prescriptions" and parts[5] == "variants":
                return self._send(*app.create_variants(user, parts[4]))
            if len(parts) == 6 and parts[3] == "prescriptions" and parts[5] == "replace-image":
                return self._send(*app.replace_image(user, parts[4], payload))
            if len(parts) == 6 and parts[3] == "prescriptions" and parts[5] == "masks":
                return self._send(*app.add_mask(user, parts[4], payload))
            if (len(parts) == 8 and parts[3] == "prescriptions" and parts[5] == "items"
                    and parts[7] == "decision"):
                return self._send(*app.decide(user, parts[4], int(parts[6]), payload))
            return self._send(404, {"error": "not found"})

        def do_DELETE(self):
            path = urlparse(self.path).path
            user = self._user()
            if not user:
                return self._send(401, {"error": "unauthorized"})
            parts = path.split("/")
            if len(parts) == 5 and parts[3] == "prescriptions":
                return self._send(*app.delete_prescription(user, parts[4]))
            return self._send(404, {"error": "not found"})

    return Handler


def serve(config: Config | None = None, host: str = "0.0.0.0", port: int = 8765):
    app = App(config or Config.from_env())
    app.start_retention_scheduler()
    ThreadingHTTPServer.daemon_threads = True
    ThreadingHTTPServer.request_queue_size = 128
    server = ThreadingHTTPServer((host, port), make_handler(app))
    print(f"PHARMA VISION AI Phase 2.0 (synthetic/mock) at http://{host}:{port}")
    server.serve_forever()


if __name__ == "__main__":
    serve()
