import uuid
from dataclasses import dataclass
from fastapi import Cookie, Depends, Header, HTTPException, Request, status
from sqlalchemy import text
from app.core.crypto import sha256_str
from app.core.security import get_current_user
from app.db.session import AsyncSessionLocal
from app.models.client import UserModel

ROLE_FALLBACK_MAP = {
    "owner": "OWNER",
    "admin": "ADMIN",
    "finance_user": "FINANCE_MANAGER",
    "auditor": "AUDITOR",
    "viewer": "VIEWER",
}
PRIVILEGED_ROLES = {"OWNER", "ADMIN", "APPROVER"}

@dataclass(frozen=True)
class AuthContext:
    user_id: uuid.UUID
    organization_id: uuid.UUID
    role: str
    mfa_enabled: bool
    mfa_verified: bool
    request_id: str

async def get_auth_context(
    request: Request,
    current_user: UserModel = Depends(get_current_user),
    finos_mfa_sid: str | None = Cookie(default=None),
    x_mfa_session: str | None = Header(default=None),
) -> AuthContext:
    org_id = current_user.organization_id
    user_id = current_user.id

    async with AsyncSessionLocal() as db:
        async with db.begin():
            await db.execute(text("SELECT set_config('app.current_org_id', :oid, true)"), {"oid": str(org_id)})
            await db.execute(text("SELECT set_config('app.current_user_id', :uid, true)"), {"uid": str(user_id)})

            m = (
                await db.execute(
                    text("SELECT role, status FROM memberships WHERE user_id=:uid AND organization_id=:oid"),
                    {"uid": str(user_id), "oid": str(org_id)},
                )
            ).first()
            if m:
                if m.status != "ACTIVE":
                    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="ORG_ACCESS_REVOKED")
                role = m.role
            else:
                existing_cnt = (await db.execute(text("SELECT count(*) FROM memberships WHERE organization_id=:oid"), {"oid": str(org_id)})).scalar_one()
                if existing_cnt == 0:
                    role = "OWNER"
                else:
                    raw_role = current_user.role.value if hasattr(current_user.role, "value") else str(current_user.role)
                    role = ROLE_FALLBACK_MAP.get(raw_role.lower(), "FINANCE_MANAGER")
                await db.execute(
                    text("INSERT INTO memberships (organization_id, user_id, role, status) VALUES (:oid, :uid, :r, 'ACTIVE') ON CONFLICT DO NOTHING"),
                    {"oid": str(org_id), "uid": str(user_id), "r": role},
                )

            u_row = (
                await db.execute(text("SELECT COALESCE(mfa_enabled, false) AS mfa_enabled FROM users WHERE id=:uid"), {"uid": str(user_id)})
            ).first()
            mfa_enabled = bool(u_row and u_row.mfa_enabled)

            mfa_verified = False
            raw_mfa = x_mfa_session or finos_mfa_sid
            if raw_mfa:
                sess = (
                    await db.execute(
                        text(
                            "SELECT mfa_verified FROM user_sessions "
                            "WHERE user_id=:uid AND active_organization_id=:oid AND token_hash=:th "
                            "AND revoked_at IS NULL AND expires_at > now()"
                        ),
                        {"uid": str(user_id), "oid": str(org_id), "th": sha256_str(raw_mfa)},
                    )
                ).first()
                mfa_verified = bool(sess and sess.mfa_verified)

            return AuthContext(
                user_id=user_id,
                organization_id=org_id,
                role=role,
                mfa_enabled=mfa_enabled,
                mfa_verified=mfa_verified,
                request_id=request.headers.get("X-Request-ID", str(uuid.uuid4())),
            )

async def get_org_db(ctx: AuthContext = Depends(get_auth_context)):
    async with AsyncSessionLocal() as session:
        async with session.begin():
            await session.execute(
                text("SELECT set_config('app.current_org_id', :oid, true)"),
                {"oid": str(ctx.organization_id)},
            )
            yield session

def require_roles(*allowed_roles: str, require_mfa_if_enabled: bool = True):
    async def _guard(ctx: AuthContext = Depends(get_auth_context)) -> AuthContext:
        if ctx.role not in allowed_roles:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="INSUFFICIENT_ROLE")
        if require_mfa_if_enabled and ctx.mfa_enabled and ctx.role in PRIVILEGED_ROLES and not ctx.mfa_verified:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"code": "STEP_UP_MFA_REQUIRED", "message": "TOTP verification required for this action."},
            )
        return ctx
    return _guard
