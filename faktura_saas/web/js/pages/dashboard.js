import { get } from "../api.js";
import { h, icon, clear, money, ago, statusBadge, empty, skeleton, lineChart, donut, CHART, meter, badge } from "../ui.js";

const STATUS_COLOR = { validated: CHART.sky, needs_review: CHART.warn, needs_input: CHART.peach, approved: CHART.ok, exported: CHART.teal,
  processing: CHART.lav, failed: CHART.err, draft: CHART.slate };

function invRow(i) {
  return h("a.list-item", { href: "#/invoices/" + i.id },
    h("span.kind-dot." + i.kind, icon(i.kind === "created" ? "filePlus" : "fileCheck", "sm")),
    h("div.grow", h("div", { style: { fontWeight: 580 } }, i.number || "Nömrəsiz"), h("div.meta", (i.counterparty || "—") + " · " + ago(i.created_at))),
    h("div", { style: { textAlign: "right" } }, h("div.money.small", money(i.grand_total, i.currency)), statusBadge(i.status, i.status_label)));
}

export async function renderDashboard(ctx) {
  const { main } = ctx;
  const body = h("div.stack", skeleton(6));
  main.append(body);
  const d = await get("/api/dashboard");
  const first = d.welcome.name.split(" ")[0];
  const s = d.stats;
  const stat = (v, l, ic, href, extra) => h("a.stat", { href }, h("span.l", icon(ic, "sm"), l), h("span.v", v), extra || null);
  const usagePct = s.usage.limit ? Math.round((s.usage.used / s.usage.limit) * 100) : 0;
  clear(body,
    h("div.page-head", h("div", h("h1", `Xoş gəlmisiniz, ${first}`), h("p", `${d.welcome.workspace} — bu gün hansı işi görmək istəyirsiniz?`))),
    h("div.action-cards", { dataset: { tour: "dashboard-actions" } },
      h("a.action.create", { href: "#/create", dataset: { tour: "action-create" } }, h("span.glyph", icon("filePlus", "lg")),
        h("div", h("h2", "Yeni faktura yarat"), h("ul", h("li", icon("check"), "Excel/CSV yüklə"), h("li", icon("check"), "Məlumatları daxil et"), h("li", icon("check"), "AI ilə faktura hazırla")))),
      h("a.action.verify", { href: "#/verify", dataset: { tour: "action-verify" } }, h("span.glyph", icon("fileCheck", "lg")),
        h("div", h("h2", "PDF fakturanı yoxla"), h("ul", h("li", icon("check"), "Mövcud PDF-i yüklə"), h("li", icon("check"), "Məlumatları çıxar"), h("li", icon("check"), "Hesablamaları və uyğunsuzluqları yoxla"))))),
    h("div.stats",
      stat(s.created, "Yaradılmış fakturalar", "filePlus", "#/invoices?kind=created"),
      stat(s.verified, "Yoxlanılmış PDF-lər", "fileCheck", "#/invoices?kind=verified"),
      stat(s.pending, "Təsdiq gözləyənlər", "clock", "#/invoices?status=pending"),
      stat(s.issues, "Uyğunsuzluqlar", "alert", "#/invoices?status=attention"),
      stat(`${s.usage.used}/${s.usage.limit}`, "Bu ay istifadə olunan limit", "chart", "#/settings/billing", meter(s.usage.used, s.usage.limit))),
    h("div.dash-mid",
      h("section.panel", h("div.panel-head", h("h3", "Son 30 gün"), h("div.legend", h("span", h("i", { style: { background: CHART.teal } }), "Yaradılan fakturalar"), h("span", h("i", { style: { background: CHART.sky } }), "Yoxlanılan PDF-lər"))),
        h("div.panel-body", (s.created + s.verified) ? lineChart(d.series.days.map((x) => x.slice(8, 10) + "." + x.slice(5, 7)),
          [{ name: "Yaradılan", values: d.series.created, color: CHART.teal }, { name: "Yoxlanılan", values: d.series.verified, color: CHART.sky }])
          : empty("chart", "Hələ məlumat yoxdur", "İlk fakturanı yaratdıqdan və ya yoxladıqdan sonra dinamika burada görünəcək."))),
      h("section.panel", h("div.panel-head", h("h3", "Status bölgüsü")),
        h("div.panel-body.row", { style: { justifyContent: "center", gap: "22px" } }, d.status_breakdown.length ? [
          donut(d.status_breakdown.map((x) => ({ label: x.label, value: x.count, color: STATUS_COLOR[x.status] || CHART.slate }))),
          h("div.stack-sm", d.status_breakdown.map((x) => h("a.row.small", { href: "#/invoices?status=" + x.status, style: { color: "var(--ink-2)" } },
            h("i", { style: { width: "10px", height: "10px", borderRadius: "3px", background: STATUS_COLOR[x.status] || CHART.slate } }), x.label, h("b.num", String(x.count)))))]
          : empty("layers", "Sənəd yoxdur")))),
    h("div.grid.g2",
      h("section.panel", h("div.panel-head", h("h3", "Son fakturalar"), h("a.small", { href: "#/invoices" }, "Hamısı")),
        d.recent.length ? h("div.list", d.recent.map(invRow)) : empty("files", "Faktura yoxdur", "Yeni faktura yaradın və ya PDF yükləyin.", h("a.btn.primary.sm", { href: "#/create" }, "Faktura yarat"))),
      h("section.panel", h("div.panel-head", h("h3", "Diqqət tələb edən sənədlər"), h("a.small", { href: "#/invoices?status=attention" }, "Hamısı")),
        d.attention.length ? h("div.list", d.attention.map(invRow)) : empty("checkCircle", "Hər şey qaydasındadır", "Yoxlama tələb edən sənəd yoxdur."))),
    h("div.grid.g3",
      h("section.panel", h("div.panel-head", h("h3", "Son fəaliyyətlər")),
        d.activity.length ? h("div.list", d.activity.map((a) => h("div.list-item", h("span.kind-dot.agent", icon("user", "sm")),
          h("div.grow", h("div.small", h("b", a.user || "Sistem"), " " + a.label.toLowerCase()), h("div.meta", ago(a.at))))))
          : empty("clock", "Fəaliyyət yoxdur")),
      h("section.panel", h("div.panel-head", h("h3", "AI agent fəaliyyəti"), h("a.small", { href: "#/agents" }, "Mərkəz")),
        d.agent_activity.length ? h("div.list", d.agent_activity.map((e) => h("div.list-item", h("span.kind-dot.agent", icon("cpu", "sm")),
          h("div.grow", h("div.small", h("b", e.name), " ", e.message ? "— " + e.message : ""), h("div.meta", ago(e.at))),
          badge(e.status === "completed" ? "tamamlandı" : e.status === "failed" ? "xəta" : "keçildi", e.status === "completed" ? "ok" : e.status === "failed" ? "err" : ""))))
          : empty("cpu", "Agentlər hələ işləməyib", "İlk sənəddən sonra real hadisələr görünəcək.")),
      h("section.panel", h("div.panel-head", h("h3", "İxrac tarixçəsi"), h("a.small", { href: "#/exports" }, "İxraclar")),
        d.exports.length ? h("div.list", d.exports.map((e) => h("a.list-item", { href: "#/invoices/" + e.invoice_id }, h("span.kind-dot.export", icon("export", "sm")),
          h("div.grow", h("div.small", h("b", e.number || "—"), " · " + e.target.toUpperCase()), h("div.meta", ago(e.at))), statusBadge(e.status, e.status === "done" ? "hazır" : e.status === "blocked" ? "bloklandı" : e.status))))
          : empty("export", "İxrac yoxdur", "Təsdiqlənmiş faktura ixrac edildikdə burada görünəcək."))),
    h("section.panel.panel-pad", h("div.row.between", h("h3", "Plan istifadəsi — " + d.plan.plan_name), h("a.btn.sm", { href: "#/settings/billing" }, "Planları müqayisə et")),
      h("div.grid.g3", { style: { marginTop: "14px" } }, [["invoice_ops", "Faktura əməliyyatları"], ["chat_messages", "Chatbot mesajları"], ["users", "İstifadəçilər"]].map(([k, l]) => {
        const m = d.plan.metrics[k];
        return h("div", h("div.row.between.small", h("span.muted", l), h("b.num", `${m.used} / ${m.limit}`)), meter(m.used, m.limit));
      })),
      usagePct >= 80 ? h("p.small", { style: { marginTop: "12px", color: "var(--warn)" } }, "Aylıq limitin 80%-dən çoxu istifadə olunub.") : null));
}
