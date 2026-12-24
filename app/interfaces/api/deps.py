from fastapi import Depends,HTTPException, status
from app.config import settings
from sqlalchemy.ext.asyncio import AsyncSession
from app.infrastructure.database.session import get_db
from app.infrastructure.database.repositories.user_repository import SQLAlchemyUserRepository
from app.infrastructure.security.password_hasher import BcryptPasswordService
from app.infrastructure.security.jwt_service import JWTTokenService
from app.application.use_cases.auth.register_user import RegisterUserUseCase
from app.application.use_cases.auth.login_user import LoginUserUseCase
from app.application.use_cases.auth.google_login import GoogleLoginUseCase
from app.application.use_cases.auth.refresh_token import RefreshTokenUseCase
from uuid import UUID
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from app.infrastructure.database.repositories.revoked_tokens_repository import SQLAlchemyRevokedTokenRepository
from app.application.use_cases.auth.logout_user import LogoutUserUseCase
from app.infrastructure.security.firebase_verifer import FirebaseTokenVerifier
from app.infrastructure.database.repositories.medication_repository import SQLAlchemyMedicationRepository
from app.infrastructure.database.repositories.dose_log_repository import SQLAlchemyDoseLogRepository
from app.infrastructure.database.repositories.device_token_repository import SQLAlchemyDeviceTokenRepository
from app.infrastructure.database.repositories.notification_repository import SQLAlchemyNotificationRepository
from app.infrastructure.notifications.push_notifier import FCMPushNotifier
from app.infrastructure.email.brevo_email_service import BrevoEmailService
from app.infrastructure.database.repositories.password_reset_repository import SQLAlchemyPasswordResetRepository
from app.application.use_cases.auth.password_reset import (
    ChangePasswordUseCase, RequestPasswordResetUseCase, ResetPasswordUseCase,
    token_predates_password_change,
)

bearer_scheme = HTTPBearer()
optional_bearer = HTTPBearer(auto_error=False)

def get_user_repository(session: AsyncSession = Depends(get_db)) -> SQLAlchemyUserRepository:
    return SQLAlchemyUserRepository(session)

def get_password_service() -> BcryptPasswordService:
    return BcryptPasswordService()

def get_token_service() -> JWTTokenService:
    return JWTTokenService()

def get_register_use_case(
    user_repo=Depends(get_user_repository),
    password_service=Depends(get_password_service),
    token_service=Depends(get_token_service),
) -> RegisterUserUseCase:
    return RegisterUserUseCase(user_repo, password_service, token_service)

def get_login_use_case(
    user_repo=Depends(get_user_repository),
    password_service=Depends(get_password_service),
    token_service=Depends(get_token_service),
) -> LoginUserUseCase:
    return LoginUserUseCase(user_repo, password_service, token_service)

def get_revoked_repository(session: AsyncSession = Depends(get_db)):
    return SQLAlchemyRevokedTokenRepository(session)

def get_refresh_use_case(
    user_repo=Depends(get_user_repository),
    token_service=Depends(get_token_service),
    revoked_repo=Depends(get_revoked_repository),
) -> RefreshTokenUseCase:
    return RefreshTokenUseCase(
        user_repo, token_service, revoked_repo,
        reuse_grace_seconds=settings.REFRESH_REUSE_GRACE_SECONDS,
    )

def get_logout_use_case(
    token_service=Depends(get_token_service),
    revoked_repo=Depends(get_revoked_repository),
) -> LogoutUserUseCase:
    return LogoutUserUseCase(token_service, revoked_repo)

async def get_current_user(
    creds: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    token_service=Depends(get_token_service),
    user_repo=Depends(get_user_repository),
    revoked_repo=Depends(get_revoked_repository),
):
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired token",
        headers={"WWW-Authenticate": "Bearer"},
    )
    payload = token_service.decode_token(creds.credentials, "access")
    if not payload or await revoked_repo.is_revoked(payload["jti"]):
        raise unauthorized
    user = await user_repo.get_by_id(UUID(payload["sub"]))
    if not user or not user.is_active or token_predates_password_change(payload, user):
        raise unauthorized
    return user


# ---- forgot / reset / change password ----

def get_email_service() -> BrevoEmailService:
    return BrevoEmailService(settings.BREVO_API_KEY, settings.EMAIL_SENDER_ADDRESS,
                             settings.EMAIL_SENDER_NAME)


def get_password_reset_repository(session: AsyncSession = Depends(get_db)):
    return SQLAlchemyPasswordResetRepository(session)


def get_request_password_reset_use_case(
    user_repo=Depends(get_user_repository),
    reset_repo=Depends(get_password_reset_repository),
    email=Depends(get_email_service),
) -> RequestPasswordResetUseCase:
    return RequestPasswordResetUseCase(
        user_repo, reset_repo, email, settings.SECRET_KEY,
        code_minutes=settings.PASSWORD_RESET_CODE_MINUTES,
        resend_seconds=settings.PASSWORD_RESET_RESEND_SECONDS,
    )


def get_reset_password_use_case(
    user_repo=Depends(get_user_repository),
    reset_repo=Depends(get_password_reset_repository),
    password_service=Depends(get_password_service),
) -> ResetPasswordUseCase:
    return ResetPasswordUseCase(user_repo, reset_repo, password_service,
                                settings.SECRET_KEY,
                                max_attempts=settings.PASSWORD_RESET_MAX_ATTEMPTS)


def get_change_password_use_case(
    user_repo=Depends(get_user_repository),
    password_service=Depends(get_password_service),
    token_service=Depends(get_token_service),
) -> ChangePasswordUseCase:
    return ChangePasswordUseCase(user_repo, password_service, token_service)


def get_firebase_verifier() -> FirebaseTokenVerifier:
    return FirebaseTokenVerifier()

def get_google_login_use_case(
    user_repo=Depends(get_user_repository),
    token_service=Depends(get_token_service),
    verifier=Depends(get_firebase_verifier),
) -> GoogleLoginUseCase:
    return GoogleLoginUseCase(user_repo, token_service, verifier)

def get_medication_repository(session: AsyncSession = Depends(get_db)):
    return SQLAlchemyMedicationRepository(session)


def get_dose_log_repository(session: AsyncSession = Depends(get_db)):
    return SQLAlchemyDoseLogRepository(session)


def get_device_token_repository(session: AsyncSession = Depends(get_db)):
    return SQLAlchemyDeviceTokenRepository(session)


def get_push_service() -> FCMPushNotifier:
    return FCMPushNotifier()


def get_notification_repository(session: AsyncSession = Depends(get_db)):
    return SQLAlchemyNotificationRepository(session)


# ---- health records, vitals, mood, cycle, pregnancy, feedback ----

from app.infrastructure.database.repositories.health_repositories import (  # noqa: E402
    SQLAlchemyCycleRepository, SQLAlchemyFeedbackRepository,
    SQLAlchemyHealthRecordRepository, SQLAlchemyMoodRepository,
    SQLAlchemyPregnancyRepository, SQLAlchemyUserProfileRepository,
    SQLAlchemyVitalRepository,
)


def get_health_record_repository(session: AsyncSession = Depends(get_db)):
    return SQLAlchemyHealthRecordRepository(session)


def get_vital_repository(session: AsyncSession = Depends(get_db)):
    return SQLAlchemyVitalRepository(session)


def get_mood_repository(session: AsyncSession = Depends(get_db)):
    return SQLAlchemyMoodRepository(session)


def get_cycle_repository(session: AsyncSession = Depends(get_db)):
    return SQLAlchemyCycleRepository(session)


def get_pregnancy_repository(session: AsyncSession = Depends(get_db)):
    return SQLAlchemyPregnancyRepository(session)


def get_feedback_repository(session: AsyncSession = Depends(get_db)):
    return SQLAlchemyFeedbackRepository(session)


def get_user_profile_repository(session: AsyncSession = Depends(get_db)):
    return SQLAlchemyUserProfileRepository(session)


# ---- medicine information assistant ----

from app.application.use_cases.assistant.ask_medicine_question import AskMedicineQuestionUseCase  # noqa: E402
from app.infrastructure.database.pgvector import KnowledgeBaseStatus  # noqa: E402
from app.infrastructure.database.repositories.medicine_knowledge_repository import (  # noqa: E402
    SQLAlchemyAssistantUsageRepository, SQLAlchemyMedicineKnowledgeRepository,
)
from app.infrastructure.embeddings.fastembed_service import FastEmbedService  # noqa: E402

_embedder: FastEmbedService | None = None
_llm_clients: dict = {}


def get_embedding_service() -> FastEmbedService:
    """One model in memory for the whole process."""
    global _embedder
    if _embedder is None:
        _embedder = FastEmbedService(
            settings.EMBEDDING_MODEL, settings.EMBEDDING_DIMENSIONS, settings.EMBEDDING_CACHE_DIR,
        )
    return _embedder


def _llm_client(provider: str):
    """One client (and connection pool) per provider for the whole process."""
    if provider not in _llm_clients:
        if provider == "gemini":
            from google import genai
            _llm_clients[provider] = genai.Client(api_key=settings.GEMINI_API_KEY)
        else:
            import groq
            _llm_clients[provider] = groq.AsyncGroq(api_key=settings.GROQ_API_KEY)
    return _llm_clients[provider]


def _medicine_assistant(session: AsyncSession):
    """Gemini first, then Groq; only providers with a key are used."""
    from app.infrastructure.llm.fallback_assistant import FallbackMedicineAssistant
    common = dict(
        knowledge=SQLAlchemyMedicineKnowledgeRepository(session),
        embedder=get_embedding_service(),
        max_searches=settings.ASSISTANT_MAX_SEARCHES,
        search_results=settings.ASSISTANT_SEARCH_RESULTS,
        min_similarity=settings.ASSISTANT_MIN_SIMILARITY,
    )
    assistants = []
    if settings.GEMINI_API_KEY:
        from app.infrastructure.llm.gemini_medicine_assistant import GeminiMedicineAssistant
        assistants.append(("Gemini", GeminiMedicineAssistant(
            client=_llm_client("gemini"), model=settings.GEMINI_MODEL,
            fallback_model=settings.GEMINI_FALLBACK_MODEL, **common,
        )))
    if settings.GROQ_API_KEY:
        from app.infrastructure.llm.groq_medicine_assistant import GroqMedicineAssistant
        assistants.append(("Groq", GroqMedicineAssistant(
            client=_llm_client("groq"), model=settings.GROQ_MODEL, **common,
        )))
    if not assistants:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The medicine assistant is not set up on this server yet.",
        )
    return FallbackMedicineAssistant(assistants)


def get_ask_medicine_question_use_case(
    session: AsyncSession = Depends(get_db),
) -> AskMedicineQuestionUseCase:
    if not KnowledgeBaseStatus.ready:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The medicine assistant is not available on this server yet.",
        )
    return AskMedicineQuestionUseCase(
        assistant=_medicine_assistant(session),
        usage=SQLAlchemyAssistantUsageRepository(session),
        daily_limit=settings.ASSISTANT_DAILY_QUESTION_LIMIT,
    )
