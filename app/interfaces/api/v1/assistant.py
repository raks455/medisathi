from fastapi import APIRouter, Depends, HTTPException, status

from app.application.dto.assistant_dto import AskQuestionRequest, AskQuestionResponse, SourceOut
from app.application.interfaces.medicine_assistant import AssistantUnavailableError, ChatTurn
from app.application.use_cases.assistant.ask_medicine_question import (
    DISCLAIMER, AskMedicineQuestionUseCase, DailyLimitReachedError,
)
from app.interfaces.api.deps import get_ask_medicine_question_use_case, get_current_user

router = APIRouter(prefix="/assistant", tags=["Medicine assistant"])


@router.post(
    "/ask",
    response_model=AskQuestionResponse,
    summary="Ask about a medicine; answered only from trusted documents",
)
async def ask(
    data: AskQuestionRequest,
    current_user=Depends(get_current_user),
    use_case: AskMedicineQuestionUseCase = Depends(get_ask_medicine_question_use_case),
):
    try:
        answer = await use_case.execute(
            user_id=current_user.id,
            question=data.question,
            history=[ChatTurn(role=t.role, content=t.content) for t in data.history],
            language=data.language,
        )
    except DailyLimitReachedError as e:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"You have asked {e.limit} questions in the last 24 hours. "
                   "Please try again later.",
        )
    except AssistantUnavailableError as e:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(e).capitalize() + ".")

    return AskQuestionResponse(
        answer=answer.text,
        sources=[
            SourceOut(
                number=s.number,
                title=s.passage.title,
                publisher=s.passage.publisher,
                source=s.passage.source,
                section=s.passage.section,
            )
            for s in answer.sources
        ],
        answered_from_documents=answer.answered_from_documents,
        not_covered=answer.not_covered,
        disclaimer=DISCLAIMER[data.language],
    )
