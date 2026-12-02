import { get } from "../api.js";
import { h, icon, clear, badge, ago, empty, skeleton, modal } from "../ui.js";

const STATUS = { running: ["İşləyir", "lav", true], idle: ["Hazır (son iş uğurlu)", "ok"], error: ["Son işdə xəta", "err"], never_run: ["Hələ işləməyib", ""], unavailable: ["Quraşdırılmayıb", "warn"] };
const FLOW_VERIFY = ["orchestrator", "document_reader", "ocr", "data_extraction", "financial_validator", "tax_validator", "duplicate_guard", "risk_analyzer", "po_comparator", "report_generator"];
const FLOW_CREATE = ["orchestrator", "data_mapping", "financial_validator", "tax_validator", "duplicate_guard", "erp_mapping", "invoice_generator", "export_validator"];

export async function renderAgents(ctx) {
  const { main } = ctx;
  const box = h("div", skeleton(6));
  main.append(h("div.page-head", h("div", h("h1", "AI Agent Mərkəzi"), h("p", "Statuslar yalnız backend-in real işləmə hadisələrindən götürülür. Agentlər bir-birinə strukturlaşdırılmış JSON nəticə ötürür; maliyyə qərarlarını faktura_core verir."))), box);
  let timer;
  ctx.onCleanup(() => clearTimeout(timer));
  async function load() {
    const r = await get("/api/agents");
    const by = Object.fromEntries(r.agents.map((a) => [a.code, a]));
    const flow = (codes) => h("div.flow", codes.flatMap((c, i) => [i ? icon("right", "sm arrow") : null,
      h("span.node" + (by[c].status === "running" ? ".running" : ""), h("span.badge." + (STATUS[by[c].status][1] || "x"), { style: { width: "9px", height: "9px", padding: 0 } }), by[c].name)]));
    clear(box, h("div.stack",
      h("div.grid.g2",
        h("section.panel.panel-pad.stack-sm", h("div.row.between", h("h3", "Fakturanı yoxla axını"), badge("PDF", "info")), flow(FLOW_VERIFY)),
        h("section.panel.panel-pad.stack-sm", h("div.row.between", h("h3", "Faktura yarat axını"), badge("Excel/CSV", "ok")), flow(FLOW_CREATE))),
      h("div.row", badge(`Növbədə: ${r.queue.queued || 0}`), badge(`Emal olunur: ${r.queue.running || 0}`, "lav", !!r.queue.running), badge(`Hazır: ${r.queue.done || 0}`, "ok"),
        r.queue.failed ? badge(`Uğursuz: ${r.queue.failed}`, "err") : null, badge(r.worker_running ? "Fon emalçısı işləyir" : "Fon emalçısı dayanıb", r.worker_running ? "ok" : "err"),
        badge(r.groq_configured ? "Groq chatbot qoşulub" : "Groq chatbot konfiqurasiya edilməyib", r.groq_configured ? "ok" : "warn")),
      h("div.grid.g3", r.agents.map((a) => {
        const [label, tone, live] = STATUS[a.status];
        return h("button.panel.agent-card", { type: "button", on: { click: () => events(a) } },
          h("div.row.between", h("span.kind-dot.agent", icon("cpu", "sm")), badge(label, tone, live)),
          h("div", h("h3", a.name), h("p.small.muted", { style: { marginTop: "4px" } }, a.role)),
          h("div.facts", h("div", h("b", String(a.processed)), "emal"), h("div", h("b", String(a.failed)), "xəta"), h("div", h("b", a.last_run_at ? ago(a.last_run_at) : "—"), "son iş")),
          a.last_message ? h("p.tiny.muted", a.last_message) : null);
      }))));
    if (document.visibilityState === "visible") timer = setTimeout(load, 5000);
    else timer = setTimeout(load, 15000);
  }
  async function events(a) {
    const body = h("div", skeleton(4));
    modal({ title: a.name + " — işləmə tarixçəsi", body, wide: true });
    const r = await get(`/api/agents/${a.code}/events`);
    clear(body, h("p.small.muted", { style: { marginBottom: "10px" } }, a.role),
      r.events.length ? h("div.table-wrap", h("table.t.cards", h("thead", h("tr", ["Vaxt", "Status", "Mesaj", "Müddət", "Sənəd"].map((x) => h("th", x)))),
        h("tbody", r.events.map((e) => h("tr", h("td.small", { dataset: { label: "Vaxt" } }, ago(e.at)),
          h("td", { dataset: { label: "Status" } }, badge({ started: "başladı", completed: "tamamlandı", failed: "xəta", skipped: "keçildi" }[e.status], { completed: "ok", failed: "err", started: "lav" }[e.status] || "")),
          h("td.small", { dataset: { label: "Mesaj" } }, e.message || "—"), h("td.num.small", { dataset: { label: "Müddət" } }, e.duration_ms ? e.duration_ms + " ms" : "—"),
          h("td", { dataset: { label: "Sənəd" } }, e.invoice_id ? h("a", { href: "#/invoices/" + e.invoice_id }, "aç") : "—"))))))
        : empty("cpu", "Hadisə yoxdur", "Bu agent hələ heç bir sənəd emal etməyib."));
  }
  load();
}
