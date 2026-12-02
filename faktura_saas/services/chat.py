"""Groq-backed assistant with server-side tools.

The model never computes money itself: every number it may quote comes from a tool result produced by the
backend (faktura_core / stored invoice versions). Tools are read-only and scoped to the caller's workspace;
there is deliberately NO tool that approves or exports a document.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..models import ERPConfiguration, ExportTemplate, Invoice, Workspace
from . import plans, sheets

SYSTEM_PROMPT = """Sən FAKTURA VERIFY platformasının köməkçisisən. Azərbaycan dilində qısa, dəqiq və peşəkar cavab ver.
Qaydalar:
1. Maliyyə rəqəmlərini (məbləğ, ƏDV, yekun, say) HEÇ VAXT özün hesablama və ya təxmin etmə. Yalnız alətlərin (tools) qaytardığı dəyərləri olduğu kimi göstər. Alət nəticəsində olmayan rəqəmi uydurma.
2. Vergi dərəcəsi və hüquqi qayda uydurma. Qayda yalnız şirkətin vergi cədvəlində mənbəsi ilə varsa, onu mənbəsi ilə göstər.
3. Fakturanı təsdiqləmək, ixrac etmək, silmək və ya dəyişmək imkanın yoxdur. İstifadəçi bunu istəsə, müvafiq səhifəyə yönləndir (təsdiq və ixrac yalnız istifadəçinin öz əməliyyatı ilə edilir).
4. Yalnız bu iş sahəsinin məlumatları ilə işləyirsən. Başqa şirkətlər barədə məlumat vermə.
5. Excel faylını çatda qəbul edə bilmirsən: faktura yaratmaq üçün «Faktura yarat» sihirbazına yönləndir və tələb olunan sütunları izah et.
6. SAP və 1C üçün universal format yoxdur; istifadəçinin öz sistem versiyası və rəsmi import spesifikasiyası lazımdır.
7. Bilmədiyin və ya alətdə olmayan məlumat üçün «bu məlumat mövcud deyil» de."""

TOOLS = [
    {"type": "function", "function": {"name": "get_workspace_stats", "description": "Faktura statistikası: yaradılan, yoxlanılan, təsdiq gözləyən, təsdiqlənən, ixrac edilən say.",
                                      "parameters": {"type": "object", "properties": {"period": {"type": "string", "enum": ["this_month", "last_30_days", "all"]}}, "required": ["period"]}}},
    {"type": "function", "function": {"name": "list_invoices", "description": "Fakturaların siyahısı (status və növə görə filtr).",
                                      "parameters": {"type": "object", "properties": {
                                          "status": {"type": "string", "enum": ["pending", "attention", "approved", "exported", "failed", "any"]},
                                          "kind": {"type": "string", "enum": ["created", "verified", "any"]},
                                          "limit": {"type": "integer", "minimum": 1, "maximum": 20}}, "required": ["status"]}}},
    {"type": "function", "function": {"name": "get_invoice_details", "description": "Bir fakturanın rekvizitləri, backend tərəfindən hesablanmış sətirlər və yekunlar, hesablama izahı, yoxlama tapıntıları və təsdiq statusu. 'latest' son fakturanı qaytarır.",
                                      "parameters": {"type": "object", "properties": {"reference": {"type": "string", "description": "Faktura nömrəsi, id və ya 'latest'"}}, "required": ["reference"]}}},
    {"type": "function", "function": {"name": "get_plan_usage", "description": "Cari plan, aylıq limitlər və istifadə.",
                                      "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "get_excel_format_guide", "description": "Faktura yaratmaq üçün Excel/CSV faylında tanınan sütunlar və qaydalar.",
                                      "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "get_erp_requirements", "description": "SAP/1C/Custom ixrac üçün bu iş sahəsində qurulmuş konfiqurasiyalar və məcburi sahələr.",
                                      "parameters": {"type": "object", "properties": {"system": {"type": "string", "enum": ["sap", "1c", "custom"]}}, "required": ["system"]}}},
]


class ChatUnavailable(Exception):
    pass


def _v(field):
    return (field or {}).get("value") if (field or {}).get("status") == "present" else None


class ToolBox:
    def __init__(self, db: Session, ws: Workspace):
        self.db, self.ws = db, ws
        self.actions: list[dict] = []

    def run(self, name: str, args: dict) -> dict:
        fn = getattr(self, "t_" + name, None)
        if fn is None:
            return {"error": "naməlum alət"}
        try:
            return fn(**(args or {}))
        except TypeError:
            return {"error": "alət parametrləri yanlışdır"}

    def _base(self):
        cutoff = datetime.now(timezone.utc) - timedelta(days=plans.plan(self.ws.plan)["history_days"])
        return select(Invoice).where(Invoice.workspace_id == self.ws.id, Invoice.created_at >= cutoff)

    def t_get_workspace_stats(self, period: str = "this_month") -> dict:
        q = self._base()
        now = datetime.now(timezone.utc)
        if period == "this_month":
            q = q.where(Invoice.created_at >= now.replace(day=1, hour=0, minute=0, second=0, microsecond=0))
        elif period == "last_30_days":
            q = q.where(Invoice.created_at >= now - timedelta(days=30))
        rows = self.db.execute(q).scalars().all()
        return {"period": period, "created_invoices": sum(1 for r in rows if r.kind == "created"),
                "verified_pdfs": sum(1 for r in rows if r.kind == "verified" and r.status != "failed"),
                "awaiting_approval": sum(1 for r in rows if r.status in ("validated", "needs_review", "needs_input")),
                "approved": sum(1 for r in rows if r.status == "approved"),
                "exported": sum(1 for r in rows if r.status == "exported"),
                "with_issues": sum(1 for r in rows if r.issues_count and r.status not in ("approved", "exported"))}

    def t_list_invoices(self, status: str = "any", kind: str = "any", limit: int = 10) -> dict:
        q = self._base()
        if kind in ("created", "verified"):
            q = q.where(Invoice.kind == kind)
        if status == "pending":
            q = q.where(Invoice.status.in_(("validated", "needs_review", "needs_input")))
        elif status == "attention":
            q = q.where(or_(Invoice.status.in_(("needs_review", "needs_input", "failed")), Invoice.issues_count > 0))
        elif status in ("approved", "exported", "failed"):
            q = q.where(Invoice.status == status)
        rows = self.db.execute(q.order_by(Invoice.created_at.desc()).limit(max(1, min(int(limit or 10), 20)))).scalars().all()
        self.actions.append({"label": "Fakturalarım", "href": "#/invoices" + ("?status=pending" if status == "pending" else "")})
        return {"count": len(rows), "invoices": [{"id": r.id, "number": r.number or r.source_filename, "kind": r.kind,
                                                  "status": r.status, "counterparty": r.counterparty,
                                                  "grand_total": r.grand_total, "currency": r.currency,
                                                  "issues": r.issues_count, "created_at": r.created_at.date().isoformat()} for r in rows]}

    def t_get_invoice_details(self, reference: str = "latest") -> dict:
        from . import invoice_service as svc
        q = self._base()
        ref = (reference or "latest").strip()[:80]
        if ref.lower() in ("latest", "son", "last"):
            inv = self.db.execute(q.order_by(Invoice.created_at.desc()).limit(1)).scalar_one_or_none()
        else:
            inv = self.db.execute(q.where(or_(Invoice.id == ref, Invoice.number == ref)).limit(1)).scalar_one_or_none()
        if not inv:
            return {"error": "faktura tapılmadı"}
        ver = svc.current_version(self.db, inv)
        ap = svc.active_approval(self.db, inv, ver)
        out = {"id": inv.id, "kind": inv.kind, "number": inv.number, "status": inv.status, "approved": ap is not None,
               "approval": svc.approval_info(self.db, ap)}
        self.actions.append({"label": f"Fakturanı aç: {inv.number or inv.source_filename}", "href": f"#/invoices/{inv.id}"})
        if not ver:
            return out
        if inv.kind == "created":
            doc, comp = ver.data["doc"], ver.data.get("computed")
            out.update({"seller": doc["seller"]["name"], "buyer": doc["buyer"]["name"], "currency": doc["header"]["currency"],
                        "issue_date": doc["header"]["issue_date"]})
            if comp:
                out["lines"] = [{"line": c["line_no"], "name": ln["name"], "quantity": ln["quantity"], "unit_price": ln["unit_price"],
                                 "gross_qty_x_price": c["gross"], "discount": c["discount"], "net": c["net"],
                                 "vat_rate": c["rate"] or "ƏDV tətbiq edilməyib", "vat": c["vat"], "line_total": c["total"]}
                                for ln, c in zip(doc["lines"], comp["lines"])][:30]
                out["totals"] = {k: comp["totals"][k] for k in ("gross_total", "discount_total", "net_total", "vat_total", "grand_total")}
                out["calculation_method"] = ("Hər sətir: miqdar × vahid qiyməti = məbləğ; endirim çıxılır = net; ƏDV = net × "
                                             "vergi kodunun dərəcəsi (şirkətin vergi cədvəlindən), "
                                             f"{comp['totals']['decimal_places']} onluq, {comp['totals']['rounding']} yuvarlaqlaşdırma; "
                                             "yekun = net cəmi + ƏDV cəmi. Hesablamanı Python backend (faktura_core decimal_math) aparır.")
            v = svc.latest_validation(self.db, inv)
            if v:
                out["validation_status"] = v.status
                out["findings"] = [{"agent": f["agent"], "severity": f["severity"], "message": f["message"]} for f in v.findings][:20]
                out["missing_information"] = [q_["label"] for q_ in v.questions]
        else:
            core, res = ver.data.get("core_invoice") or {}, ver.data.get("result") or {}
            h, t = core.get("header", {}), core.get("totals", {})
            out.update({"supplier": _v(h.get("supplier_name")), "buyer": _v(h.get("buyer_name")),
                        "currency": _v(h.get("currency")), "invoice_date": _v(h.get("invoice_date")),
                        "totals_as_extracted": {"subtotal": _v(t.get("subtotal")), "vat_total": _v(t.get("vat_total")),
                                                "grand_total": _v(t.get("grand_total"))},
                        "overall_status": res.get("overall_status"),
                        "findings": [{"severity": f["severity"], "category": f["category"], "title": f["title"],
                                      "explanation": f.get("explanation"),
                                      "recalculated": (f.get("calculation") or {}).get("computed")} for f in res.get("findings", [])][:20],
                        "limitations": res.get("limitations", [])[:6]})
        return out

    def t_get_plan_usage(self) -> dict:
        u = plans.usage_summary(self.db, self.ws)
        self.actions.append({"label": "Plan və ödənişlər", "href": "#/settings/billing"})
        return {"plan": u["plan_name"], "period": u["period"], "metrics": u["metrics"], "history_days": u["history_days"],
                "max_batch_files": u["max_batch_files"]}

    def t_get_excel_format_guide(self) -> dict:
        self.actions.append({"label": "Faktura yarat", "href": "#/create"})
        return {"accepted_files": [".xlsx", ".csv (UTF-8, ; və ya , ayırıcı)"],
                "columns": [{"field": lbl, "required": req, "examples": sheets.SYNONYMS.get(f, [])[:4]}
                            for f, lbl, req in sheets.KIND_FIELDS["invoice_lines"]],
                "notes": ["Sütun adları fərqli ola bilər — sistem avtomatik uyğunlaşdırma təklif edir, siz təsdiqləyirsiniz.",
                          "Rəqəmlər 1 234,56 və ya 1234.56 formatında ola bilər; birmənalı olmayan dəyərlər soruşulur.",
                          "Vergi kodu şirkətin vergi cədvəlində olmalıdır; dərəcə oradan götürülür.",
                          "Makrolu (.xlsm) fayllar qəbul edilmir."]}

    def t_get_erp_requirements(self, system: str = "sap") -> dict:
        self.actions.append({"label": "İxrac mərkəzi", "href": "#/exports"})
        if system == "custom":
            tpls = self.db.execute(select(ExportTemplate).where(ExportTemplate.workspace_id == self.ws.id)).scalars().all()
            return {"templates": [{"name": t.name, "format": t.file_format, "columns": t.columns[:40]} for t in tpls],
                    "pro_required": not plans.has_feature(self.ws, "erp_mapping")}
        cfgs = self.db.execute(select(ERPConfiguration).where(ERPConfiguration.workspace_id == self.ws.id,
                                                              ERPConfiguration.system == system)).scalars().all()
        return {"system": system.upper(), "pro_required": not plans.has_feature(self.ws, "erp_mapping"),
                "configured": [{"name": c.name, "version": c.system_version, "configuration": c.configuration,
                                "spec": c.spec_reference, "required_fields": c.required_fields, "format": c.file_format}
                               for c in cfgs],
                "note": "Universal format yoxdur. Konfiqurasiya sizin sistem versiyanız, konfiqurasiyanız və rəsmi import "
                        "spesifikasiyanız əsasında İxrac mərkəzində yaradılır." if not cfgs else ""}


class GroqClient:
    def __init__(self, settings, transport: httpx.BaseTransport | None = None):
        self.s = settings
        self.transport = transport

    def complete(self, messages: list[dict]) -> dict:
        if not self.s.groq_configured:
            raise ChatUnavailable("not_configured")
        with httpx.Client(timeout=40, transport=self.transport) as client:
            r = client.post(f"{self.s.groq_base_url}/chat/completions",
                            headers={"Authorization": f"Bearer {self.s.groq_api_key}", "Content-Type": "application/json"},
                            json={"model": self.s.groq_model, "messages": messages, "tools": TOOLS, "tool_choice": "auto",
                                  "temperature": 0.2, "max_tokens": 900})
        if r.status_code == 401:
            raise ChatUnavailable("invalid_key")
        if r.status_code == 429:
            raise ChatUnavailable("rate_limited")
        if r.status_code >= 400:
            raise ChatUnavailable("upstream_error")
        return r.json()


def answer(client: GroqClient, toolbox: ToolBox, history: list[dict], user_message: str) -> tuple[str, list[dict]]:
    messages = [{"role": "system", "content": SYSTEM_PROMPT}] + history + [{"role": "user", "content": user_message}]
    used_tools = []
    for _ in range(4):
        data = client.complete(messages)
        msg = (data.get("choices") or [{}])[0].get("message") or {}
        calls = msg.get("tool_calls") or []
        if not calls:
            return (msg.get("content") or "").strip() or "Cavab alınmadı.", used_tools
        messages.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": calls})
        for call in calls[:4]:
            fn = (call.get("function") or {})
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            result = toolbox.run(fn.get("name", ""), args if isinstance(args, dict) else {})
            used_tools.append(fn.get("name", ""))
            messages.append({"role": "tool", "tool_call_id": call.get("id", ""),
                             "content": json.dumps(result, ensure_ascii=False, default=str)[:12000]})
    return "Sorğu çox mürəkkəb oldu; zəhmət olmasa sualı sadələşdirin.", used_tools


def count_messages(db: Session, ws_id: str) -> int:
    return plans.used(db, ws_id, "chat_messages")


__all__ = ["answer", "GroqClient", "ToolBox", "ChatUnavailable", "SYSTEM_PROMPT", "TOOLS", "count_messages", "func"]
