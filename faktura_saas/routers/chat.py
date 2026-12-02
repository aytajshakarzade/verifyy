"""AI chatbot endpoints (Groq). Disabled - and shown as such - when GROQ_API_KEY is not configured."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..deps import ApiError, Ctx, require
from ..models import ChatConversation, ChatMessage
from ..services import chat, plans
from ..services.infra import audit

router = APIRouter(prefix="/api/chat", tags=["chat"])

DATA_NOTICE = ("Mesajınız, bu söhbətin son mesajları və suala cavab vermək üçün backend-in qaytardığı iş sahəsi məlumatları "
               "(faktura nömrələri, tərəfdaş adları, məbləğlər, yoxlama nəticələri) Groq API-yə (ABŞ) göndərilir. "
               "API açarı yalnız serverdə saxlanılır. Bank hesabları maskalanır. Orijinal PDF faylları göndərilmir.")


@router.get("/status")
def status(request: Request, ctx: Ctx = Depends(require("viewer"))):
    s = request.app.state.settings
    u = plans.usage_summary(ctx.db, ctx.workspace)["metrics"]["chat_messages"]
    return {"configured": s.groq_configured, "model": s.groq_model if s.groq_configured else None,
            "consent": ctx.user.ai_data_consent, "data_notice": DATA_NOTICE, "usage": u,
            "message": None if s.groq_configured else
            "AI chatbot konfiqurasiya edilməyib: serverdə GROQ_API_KEY təyin edilməlidir (bax: SETUP.md)."}


@router.get("/conversations")
def conversations(ctx: Ctx = Depends(require("viewer"))):
    rows = ctx.db.execute(select(ChatConversation).where(ChatConversation.workspace_id == ctx.ws_id,
                                                         ChatConversation.user_id == ctx.user.id)
                          .order_by(ChatConversation.created_at.desc()).limit(30)).scalars().all()
    return {"items": [{"id": c.id, "title": c.title, "created_at": c.created_at.isoformat()} for c in rows]}


def _conv(ctx: Ctx, conv_id: str) -> ChatConversation:
    c = ctx.db.get(ChatConversation, conv_id)
    if not c or c.workspace_id != ctx.ws_id or c.user_id != ctx.user.id:
        raise ApiError(404, "Söhbət tapılmadı.")
    return c


@router.get("/conversations/{conv_id}")
def conversation(conv_id: str, ctx: Ctx = Depends(require("viewer"))):
    c = _conv(ctx, conv_id)
    msgs = ctx.db.execute(select(ChatMessage).where(ChatMessage.conversation_id == c.id, ChatMessage.role.in_(("user", "assistant")))
                          .order_by(ChatMessage.created_at)).scalars().all()
    return {"id": c.id, "title": c.title, "messages": [{"role": m.role, "content": m.content, "meta": m.meta,
                                                         "at": m.created_at.isoformat()} for m in msgs]}


@router.delete("/conversations/{conv_id}")
def delete_conversation(conv_id: str, ctx: Ctx = Depends(require("viewer"))):
    ctx.db.delete(_conv(ctx, conv_id))
    return {"ok": True}


class SendIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    conversation_id: str | None = None


@router.post("/send")
def send(body: SendIn, request: Request, ctx: Ctx = Depends(require("viewer"))):
    from .auth import limit
    limit(request, "chat:" + ctx.user.id, 20, 60)
    s = request.app.state.settings
    if not s.groq_configured:
        raise ApiError(503, "AI chatbot konfiqurasiya edilməyib (GROQ_API_KEY yoxdur).", "chat_not_configured")
    if not ctx.user.ai_data_consent:
        raise ApiError(412, "Chatbot-dan istifadə üçün Groq-a məlumat ötürülməsinə razılıq verin.", "consent_required",
                       data_notice=DATA_NOTICE)
    plans.consume(ctx.db, ctx.workspace, "chat_messages", ref="chat")
    conv = _conv(ctx, body.conversation_id) if body.conversation_id else None
    if conv is None:
        conv = ChatConversation(workspace_id=ctx.ws_id, user_id=ctx.user.id, title=body.message.strip()[:80])
        ctx.db.add(conv)
        ctx.db.flush()
    past = ctx.db.execute(select(ChatMessage).where(ChatMessage.conversation_id == conv.id,
                                                    ChatMessage.role.in_(("user", "assistant")))
                          .order_by(ChatMessage.created_at.desc()).limit(12)).scalars().all()
    history = [{"role": m.role, "content": m.content} for m in reversed(past)]
    toolbox = chat.ToolBox(ctx.db, ctx.workspace)
    client = chat.GroqClient(s, transport=getattr(request.app.state, "groq_transport", None))
    try:
        text, tools = chat.answer(client, toolbox, history, body.message.strip())
    except chat.ChatUnavailable as exc:
        msgs = {"invalid_key": "Groq API açarı etibarsızdır. Administrator açarı yoxlamalıdır.",
                "rate_limited": "Groq sorğu limiti dolub. Bir az sonra yenidən cəhd edin.",
                "not_configured": "AI chatbot konfiqurasiya edilməyib."}
        ctx.db.rollback()
        raise ApiError(502, msgs.get(str(exc), "Groq xidməti cavab vermədi. Bir az sonra yenidən cəhd edin."), "chat_upstream")
    except Exception:  # noqa: BLE001 - network errors etc.
        ctx.db.rollback()
        raise ApiError(502, "Groq xidməti ilə əlaqə qurulmadı.", "chat_upstream")
    actions = []
    for a in toolbox.actions:
        if a not in actions:
            actions.append(a)
    ctx.db.add(ChatMessage(conversation_id=conv.id, workspace_id=ctx.ws_id, role="user", content=body.message.strip()))
    ctx.db.add(ChatMessage(conversation_id=conv.id, workspace_id=ctx.ws_id, role="assistant", content=text,
                           meta={"tools": tools, "actions": actions[:4]}))
    audit(ctx.db, "chat.message", ws=ctx.ws_id, user=ctx.user.id, ip=ctx.ip, tools=tools)
    return {"conversation_id": conv.id, "reply": text, "tools": tools, "actions": actions[:4],
            "usage": plans.usage_summary(ctx.db, ctx.workspace)["metrics"]["chat_messages"]}
