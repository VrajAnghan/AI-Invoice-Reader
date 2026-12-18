"""Conversational AI assistant endpoints for AI Invoice Reader Version 2."""

import sqlite3

from fastapi import APIRouter, Depends, HTTPException

from app.config import Settings, get_settings
from app.database.database import get_db
from app.schemas.chat_schema import (
    CancelConfirmationRequest,
    CancelConfirmationResponse,
    ChatHistoryResponse,
    ChatRequest,
    ChatResponse,
)
from app.services.chat_gemini_service import ChatAssistantService
from app.services.conversation_service import (
    cancel_pending_confirmation,
    get_conversation_history,
)
from app.services.gemini_service import GeminiServiceError

router = APIRouter(prefix="/chat", tags=["Assistant"])


@router.post(
    "",
    response_model=ChatResponse,
    summary="Send a natural-language message to the AI Invoice Assistant",
)
def chat_with_assistant(
    payload: ChatRequest,
    settings: Settings = Depends(get_settings),
    conn: sqlite3.Connection = Depends(get_db),
) -> ChatResponse:
    assistant = ChatAssistantService(settings=settings)
    try:
        return assistant.process_message(
            conn=conn,
            conversation_id=payload.conversation_id,
            message=payload.message,
        )
    except GeminiServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)
    except sqlite3.Error as exc:
        raise HTTPException(status_code=500, detail=f"Database error: {exc}")


@router.get(
    "/history/{conversation_id}",
    response_model=ChatHistoryResponse,
    summary="Retrieve conversation messages, reference context, and pending confirmation",
)
def read_chat_history(
    conversation_id: str,
    conn: sqlite3.Connection = Depends(get_db),
) -> ChatHistoryResponse:
    cleaned = conversation_id.strip()
    if not cleaned:
        raise HTTPException(status_code=400, detail="conversation_id must not be empty.")
    return get_conversation_history(conn, cleaned)


@router.post(
    "/cancel",
    response_model=CancelConfirmationResponse,
    summary="Cancel any active pending confirmation for a conversation",
)
def cancel_chat_confirmation(
    payload: CancelConfirmationRequest,
    conn: sqlite3.Connection = Depends(get_db),
) -> CancelConfirmationResponse:
    return cancel_pending_confirmation(conn, payload.conversation_id)
