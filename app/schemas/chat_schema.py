"""Pydantic schemas for Version 2 conversational assistant and confirmation flow."""

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field, field_validator


class ChatRequest(BaseModel):
    """Incoming natural-language message to POST /chat."""

    conversation_id: str = Field(
        ...,
        min_length=1,
        max_length=128,
        description="Unique conversation identifier used to isolate history and confirmation state.",
    )
    message: str = Field(
        ...,
        min_length=1,
        max_length=4000,
        description="Manager's natural-language query or command.",
    )

    @field_validator("conversation_id", "message")
    @classmethod
    def _strip_and_require_non_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Value must not be empty or whitespace only.")
        return cleaned


class PendingConfirmationInfo(BaseModel):
    """Details of an action awaiting explicit manager Yes/No confirmation."""

    confirmation_id: int
    action: Literal["approve_invoice", "reject_invoice"]
    invoice_id: int
    invoice_number: Optional[str] = None
    vendor_name: Optional[str] = None
    total_amount: Optional[float] = None
    reason: Optional[str] = None
    expires_at: str


class ChatResponse(BaseModel):
    """Response returned by POST /chat."""

    conversation_id: str
    response: str
    requires_confirmation: bool = False
    pending_confirmation: Optional[PendingConfirmationInfo] = None
    referenced_invoice_ids: List[int] = Field(default_factory=list)
    tools_used: List[str] = Field(default_factory=list)


class ChatMessageRecord(BaseModel):
    """Single persisted turn in a conversation."""

    id: int
    conversation_id: str
    role: Literal["user", "assistant", "tool"]
    content: str
    tool_calls: Optional[List[Dict[str, Any]]] = None
    tool_results: Optional[List[Dict[str, Any]]] = None
    created_at: str


class ChatHistoryResponse(BaseModel):
    """Full persisted history and active confirmation state for a conversation."""

    conversation_id: str
    messages: List[ChatMessageRecord] = Field(default_factory=list)
    pending_confirmation: Optional[PendingConfirmationInfo] = None
    last_context: Dict[str, Any] = Field(default_factory=dict)


class CancelConfirmationRequest(BaseModel):
    """Payload for POST /chat/cancel."""

    conversation_id: str = Field(..., min_length=1, max_length=128)

    @field_validator("conversation_id")
    @classmethod
    def _strip_conv_id(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("conversation_id must not be empty.")
        return cleaned


class CancelConfirmationResponse(BaseModel):
    """Outcome of cancelling a pending confirmation."""

    conversation_id: str
    cancelled: bool
    message: str
