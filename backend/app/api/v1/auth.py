import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_user
from app.core.config import settings
from app.core.rate_limit import rate_limiter
from app.core.security import (
    create_access_token,
    generate_opaque_token,
    hash_password,
    hash_token,
    verify_password,
)
from app.db.session import get_db
from app.models.connection import DatabaseConnection
from app.models.user import EmailVerificationToken, PasswordResetToken, User, UserSession
from app.schemas.auth import (
    AuthTokenResponse,
    ChangePasswordRequest,
    ForgotPasswordRequest,
    LoginRequest,
    MessageResponse,
    ProfileUpdateRequest,
    ResetPasswordRequest,
    SessionResponse,
    SignupRequest,
    UserResponse,
    VerifyEmailRequest,
)
from app.services.email import send_password_reset_email, send_verification_email

router = APIRouter(prefix="/auth", tags=["Authentication"])


def _check_auth_rate_limit(request: Request, action: str) -> None:
    ip = request.client.host if request.client else "unknown"
    allowed, _, reset_in = rate_limiter.check(f"auth:{action}:{ip}", settings.AUTH_RATE_LIMIT_PER_MIN, 60)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many authentication attempts. Try again in {reset_in}s.",
            headers={"Retry-After": str(reset_in)},
        )


def _create_session_token(db: Session, user: User, request: Request) -> tuple[str, datetime]:
    jti = uuid.uuid4().hex
    token, expires_at = create_access_token(
        subject=user.id,
        jti=jti,
        extra={"role": user.role, "email": user.email},
    )
    session = UserSession(
        user_id=user.id,
        token_jti=jti,
        user_agent=(request.headers.get("user-agent") or "")[:250],
        ip_address=(request.client.host if request.client else "")[:64],
        expires_at=expires_at,
    )
    db.add(session)
    db.commit()
    return token, expires_at


@router.post("/signup", response_model=AuthTokenResponse, status_code=status.HTTP_201_CREATED)
def signup(payload: SignupRequest, request: Request, db: Session = Depends(get_db)):
    _check_auth_rate_limit(request, "signup")
    email = payload.email.lower().strip()
    existing = db.query(User).filter(User.email == email).first()
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An account with this email already exists.")

    user = User(
        email=email,
        password_hash=hash_password(payload.password),
        full_name=payload.full_name.strip(),
        company=payload.company.strip(),
        max_connections=settings.DEFAULT_MAX_CONNECTIONS_PER_USER,
        rate_limit_per_min=settings.DEFAULT_RATE_LIMIT_PER_MIN,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    raw_verify, verify_hash = generate_opaque_token()
    db.add(
        EmailVerificationToken(
            user_id=user.id,
            token_hash=verify_hash,
            expires_at=datetime.now(timezone.utc) + timedelta(hours=settings.EMAIL_VERIFICATION_EXPIRE_HOURS),
        )
    )
    db.commit()
    sent = send_verification_email(user.email, raw_verify)

    access_token, expires_at = _create_session_token(db, user, request)
    return AuthTokenResponse(
        access_token=access_token,
        expires_at=expires_at,
        user=UserResponse.model_validate(user),
        dev_verification_token=(None if (sent or settings.is_production) else raw_verify),
    )


@router.post("/login", response_model=AuthTokenResponse)
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    _check_auth_rate_limit(request, "login")
    email = payload.email.lower().strip()
    user = db.query(User).filter(User.email == email).first()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password.")
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Your account has been suspended.")

    access_token, expires_at = _create_session_token(db, user, request)
    return AuthTokenResponse(
        access_token=access_token,
        expires_at=expires_at,
        user=UserResponse.model_validate(user),
    )


@router.post("/logout", response_model=MessageResponse)
def logout(pair: tuple[User, UserSession] = Depends(get_current_user), db: Session = Depends(get_db)):
    _, session = pair
    session.is_revoked = True
    db.commit()
    return MessageResponse(message="Logged out successfully.")


@router.post("/verify-email", response_model=MessageResponse)
def verify_email(payload: VerifyEmailRequest, db: Session = Depends(get_db)):
    token_hash = hash_token(payload.token)
    record = db.query(EmailVerificationToken).filter(EmailVerificationToken.token_hash == token_hash).first()
    if not record or record.used_at is not None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or already-used verification token.")
    exp = record.expires_at
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    if exp < datetime.now(timezone.utc):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Verification token has expired.")

    user = db.query(User).filter(User.id == record.user_id).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    user.is_verified = True
    record.used_at = datetime.now(timezone.utc)
    db.commit()
    return MessageResponse(message="Email verified successfully.")


@router.post("/forgot-password", response_model=MessageResponse)
def forgot_password(payload: ForgotPasswordRequest, request: Request, db: Session = Depends(get_db)):
    _check_auth_rate_limit(request, "forgot")
    email = payload.email.lower().strip()
    user = db.query(User).filter(User.email == email).first()
    dev_token = None
    if user:
        raw_reset, reset_hash = generate_opaque_token()
        db.add(
            PasswordResetToken(
                user_id=user.id,
                token_hash=reset_hash,
                expires_at=datetime.now(timezone.utc) + timedelta(minutes=settings.PASSWORD_RESET_EXPIRE_MINUTES),
            )
        )
        db.commit()
        sent = send_password_reset_email(user.email, raw_reset)
        if not sent and not settings.is_production:
            dev_token = raw_reset
    # Always return generic message to avoid email enumeration
    return MessageResponse(
        message="If an account matches that email, a password reset link has been sent.",
        dev_token=dev_token,
    )


@router.post("/reset-password", response_model=MessageResponse)
def reset_password(payload: ResetPasswordRequest, db: Session = Depends(get_db)):
    token_hash = hash_token(payload.token)
    record = db.query(PasswordResetToken).filter(PasswordResetToken.token_hash == token_hash).first()
    if not record or record.used_at is not None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or already-used reset token.")
    exp = record.expires_at
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    if exp < datetime.now(timezone.utc):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Reset token has expired.")

    user = db.query(User).filter(User.id == record.user_id).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")

    user.password_hash = hash_password(payload.new_password)
    record.used_at = datetime.now(timezone.utc)
    # Revoke all active sessions after password reset
    db.query(UserSession).filter(UserSession.user_id == user.id, UserSession.is_revoked == False).update(
        {"is_revoked": True}
    )
    db.commit()
    return MessageResponse(message="Password has been reset. Please log in with your new password.")


@router.get("/me", response_model=UserResponse)
def get_me(user: User = Depends(get_user)):
    return UserResponse.model_validate(user)


@router.patch("/me", response_model=UserResponse)
def update_profile(payload: ProfileUpdateRequest, user: User = Depends(get_user), db: Session = Depends(get_db)):
    if payload.full_name is not None:
        user.full_name = payload.full_name.strip()
    if payload.company is not None:
        user.company = payload.company.strip()
    if payload.routing_strategy is not None:
        user.routing_strategy = payload.routing_strategy
    if payload.default_connection_id is not None:
        if payload.default_connection_id == "":
            user.default_connection_id = None
        else:
            conn = (
                db.query(DatabaseConnection)
                .filter(DatabaseConnection.id == payload.default_connection_id, DatabaseConnection.user_id == user.id)
                .first()
            )
            if not conn:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Selected default connection not found.")
            user.default_connection_id = conn.id
    db.commit()
    db.refresh(user)
    return UserResponse.model_validate(user)


@router.post("/change-password", response_model=MessageResponse)
def change_password(payload: ChangePasswordRequest, user: User = Depends(get_user), db: Session = Depends(get_db)):
    if not verify_password(payload.current_password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Current password is incorrect.")
    user.password_hash = hash_password(payload.new_password)
    db.commit()
    return MessageResponse(message="Password updated successfully.")


@router.get("/sessions", response_model=list[SessionResponse])
def list_sessions(user: User = Depends(get_user), db: Session = Depends(get_db)):
    sessions = (
        db.query(UserSession)
        .filter(UserSession.user_id == user.id)
        .order_by(UserSession.created_at.desc())
        .limit(20)
        .all()
    )
    return [SessionResponse.model_validate(s) for s in sessions]


@router.delete("/sessions/{session_id}", response_model=MessageResponse)
def revoke_session(session_id: str, user: User = Depends(get_user), db: Session = Depends(get_db)):
    session = db.query(UserSession).filter(UserSession.id == session_id, UserSession.user_id == user.id).first()
    if not session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found.")
    session.is_revoked = True
    db.commit()
    return MessageResponse(message="Session revoked.")
