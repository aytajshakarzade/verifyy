import { get, blob } from "../api.js";
import { h, icon, clear, money, empty, skeleton, barChart, CHART, select, download } from "../ui.js";

const MONTHS = ["Yan", "Fev", "Mar", "Apr", "May", "İyn", "İyl", "Avq", "Sen", "Okt", "Noy", "Dek"];

export async function renderReports(ctx) {
  const { main } = ctx;
  const range = select("months", [["3", "Son 3 ay"], ["6", "Son 6 ay"], ["12", "Son 12 ay"]], "6");
  const box = h("div");
  main.append(h("div.page-head", h("div", h("h1", "Hesabatlar"), h("p", "Bütün rəqəmlər iş sahənizin məlumat bazasından hesablanır.")),
    h("div.row.actions", range, h("button.btn", { type: "button", on: { click: async () => download(await blob("/api/reports/export.csv"), "faktura-hesabat.csv") } }, icon("download", "sm"), "CSV yüklə"))), box);
  range.addEventListener("change", load);
  async function load() {
    clear(box, skeleton(6));
    const r = await get("/api/reports?months=" + range.value);
    const labels = r.months.map((m) => MONTHS[parseInt(m.month.slice(5), 10) - 1] + " " + m.month.slice(2, 4));
    clear(box, h("div.stack",
      h("section.panel", h("div.panel-head", h("h3", "Aylıq dinamika"), h("div.legend", [["Yaradılan", CHART.teal], ["Yoxlanılan", CHART.sky], ["Təsdiqlənən", CHART.ok]].map(([l, c]) => h("span", h("i", { style: { background: c } }), l)))),
        h("div.panel-body", r.months.length ? barChart(labels, [{ name: "Yaradılan", values: r.months.map((m) => m.created), color: CHART.teal },
          { name: "Yoxlanılan", values: r.months.map((m) => m.verified), color: CHART.sky }, { name: "Təsdiqlənən", values: r.months.map((m) => m.approved), color: CHART.ok }])
          : empty("chart", "Bu dövrdə sənəd yoxdur"))),
      h("div.grid.g2",
        h("section.panel", h("div.panel-head", h("h3", "Təsdiqlənmiş məbləğlər")), r.approved_totals.length ? h("table.t", h("thead", h("tr", h("th", "Növ"), h("th", "Valyuta"), h("th.num", "Cəm"))),
          h("tbody", r.approved_totals.map((t) => h("tr", h("td", t.kind === "created" ? "Yaradılan" : "Yoxlanılan PDF"), h("td", t.currency), h("td.num", money(t.total))))))
          : empty("card", "Təsdiqlənmiş faktura yoxdur")),
        h("section.panel", h("div.panel-head", h("h3", "Aylıq cədvəl")), h("table.t", h("thead", h("tr", ["Ay", "Yaradılan", "Yoxlanılan", "Təsdiq", "Problemli"].map((x, i) => h("th" + (i ? ".num" : ""), x)))),
          h("tbody", r.months.map((m) => h("tr", h("td", m.month), h("td.num", String(m.created)), h("td.num", String(m.verified)), h("td.num", String(m.approved)), h("td.num", String(m.issues)))))))),
      r.advanced ? h("div.grid.g3",
        listPanel("Ən çox tərəfdaşlar", r.top_counterparties, (x) => [x.name, String(x.count)]),
        listPanel("Tapıntı kateqoriyaları", r.finding_categories, (x) => [x.name, String(x.count)]),
        listPanel("İxrac formatları", r.exports_by_target, (x) => [x.target.toUpperCase(), String(x.count)]))
        : h("div.lock-card", icon("lock", "lg"), h("div", h("b", r.locked_message), h("a.btn.sm", { href: "#/settings/billing", style: { marginTop: "8px" } }, "Planlar")))));
  }
  load();
}
function listPanel(title, items, fn) {
  return h("section.panel", h("div.panel-head", h("h3", title)), items && items.length ? h("div.list", items.map((x) => { const [a, b] = fn(x); return h("div.list-item", h("span.grow.small", a), h("b.num", b)); })) : empty("chart", "Məlumat yoxdur"));
}
