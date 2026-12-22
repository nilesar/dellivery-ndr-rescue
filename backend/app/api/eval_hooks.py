# backend/app/api/eval_hooks.py
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.orchestrator import NDRAgentOrchestrator
from app.config import get_settings
from app.db.database import get_db

router = APIRouter(prefix="/api/eval", tags=["eval-hooks"])
_orchestrator = NDRAgentOrchestrator()


def _ensure_enabled() -> None:
    if not get_settings().enable_eval_hooks:
        raise HTTPException(status_code=404, detail="Eval hooks disabled")


class StartEvalConversationRequest(BaseModel):
    awb: str
    tms_api_key: str


class EvalMessageItem(BaseModel):
    text: str


class StartEvalConversationResponse(BaseModel):
    conversation_id: str
    messages: list[EvalMessageItem]


class DeliverEvalMessageRequest(BaseModel):
    text: str


class DeliverEvalMessageResponse(BaseModel):
    messages: list[EvalMessageItem]


@router.post(
    "/conversations",
    response_model=StartEvalConversationResponse,
    dependencies=[Depends(_ensure_enabled)],
)
async def start_eval_conversation(
    body: StartEvalConversationRequest,
    db: AsyncSession = Depends(get_db),
) -> StartEvalConversationResponse:
    conv, replies = await _orchestrator.start_conversation(
        db=db,
        awb=body.awb,
        tms_api_key=body.tms_api_key,
    )
    return StartEvalConversationResponse(
        conversation_id=conv.id,
        messages=[EvalMessageItem(text=t) for t in replies],
    )


@router.post(
    "/conversations/{conversation_id}/messages",
    response_model=DeliverEvalMessageResponse,
    dependencies=[Depends(_ensure_enabled)],
)
async def deliver_eval_message(
    conversation_id: str,
    body: DeliverEvalMessageRequest,
    db: AsyncSession = Depends(get_db),
) -> DeliverEvalMessageResponse:
    try:
        replies = await _orchestrator.handle_customer_message(
            db=db,
            conversation_id=conversation_id,
            customer_text=body.text,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    return DeliverEvalMessageResponse(
        messages=[EvalMessageItem(text=t) for t in replies]
    )