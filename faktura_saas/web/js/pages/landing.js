import { get } from "../api.js";
import { h, icon, clear, badge, money } from "../ui.js";

const SAMPLE = [
  ["Polad boru DN50", "4", "12,50", "50,00"],
  ["Montaj xidməti", "1,5", "40,00", "60,00"],
  ["Kran klapanı", "2", "18,75", "37,50"],
];

function jump(id, tag, label) {
  return h(tag, { href: "#" + id, on: { click: (e) => { e.preventDefault(); document.getElementById(id)?.scrollIntoView({ behavior: "smooth" }); } } }, label);
}

function preview() {
  const sheetRows = SAMPLE.map((r) => h("div.r", h("span", r[0]), h("span", r[1]), h("span", r[2])));
  const lines = SAMPLE.map((r) => h("div.ln", h("span", `${r[0]} · ${r[1]} × ${r[2]}`), h("span", r[3])));
  const vat = h("div.ln", h("span", "ƏDV 18% (şirkətin vergi cədvəlindən)"), h("span", "26,55"));
  const sum = h("div.sum", h("span", "Yekun"), h("span.money", "0,00 AZN"));
  const chips = ["Data Mapping", "Financial Validator", "Tax Validator", "Duplicate Guard", "Invoice Generator"].map((n) => badge(n, "lav"));
  const box = h("div.preview", { "aria-label": "Məhsulun nümunə önizləməsi" },
    h("div.preview-label", badge("Nümunə önizləmə", "teal")),
    h("div.ledger",
      h("div.sheet", h("div.r.h", h("span", "Məhsul adı"), h("span", "Miqdar"), h("span", "Qiymət")), sheetRows),
      icon("arrow", "lg"),
      h("div.paper", h("div.top", h("div", h("div.ttl", "HESAB-FAKTURA"), h("div.tiny.muted", "№ XS-00042 · 02.12.2026")), h("span.tiny.muted", "Xəzər Sənaye MMC")),
        lines, vat, sum)),
    h("div.agent-strip", chips));
  // one orchestrated moment: rows feed into the invoice, the total is the sum the backend would print
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const totals = ["50,00", "110,00", "147,50", "174,05"];
  const steps = [...sheetRows.map((r, i) => () => { sheetRows.forEach((x) => x.classList.remove("lit")); r.classList.add("lit"); lines[i].classList.add("on"); sum.lastChild.textContent = totals[i] + " AZN"; }),
    () => { sheetRows.forEach((x) => x.classList.remove("lit")); vat.classList.add("on"); sum.lastChild.textContent = totals[3] + " AZN"; chips.forEach((c) => c.classList.replace("lav", "ok")); }];
  if (reduce) steps.forEach((f) => f());
  else steps.forEach((f, i) => setTimeout(f, 700 + i * 650));
  return box;
}

export async function renderLanding(root) {
  document.title = "FAKTURA VERIFY — faktura yaratma və yoxlama platforması";
  const plansBox = h("div.plans", h("div.skel", { style: { height: "260px" } }), h("div.skel", { style: { height: "260px" } }), h("div.skel", { style: { height: "260px" } }));
  const page = h("div.lp",
    h("header.lp-nav", h("div.in",
      h("a.brand", { href: "#/", style: { padding: 0 } }, h("span.brand-mark", icon("fileCheck")), "FAKTURA VERIFY"),
      h("nav.links.grow", jump("features", "a", "İmkanlar"), jump("how", "a", "Necə işləyir"), jump("agents", "a", "AI agentlər"),
        jump("plans", "a", "Planlar"), jump("faq", "a", "Suallar")),
      h("a.btn.ghost", { href: "#/login" }, "Daxil ol"), h("a.btn.primary", { href: "#/register" }, "Pulsuz başla"))),
    h("main",
      h("section.wrap.hero",
        h("div",
          h("h1", "Excel məlumatlarından hazır faktura yarat. PDF fakturalarını yoxla. Qalan işi AI agentlərinə həvalə et."),
          h("p.lede", "FAKTURA VERIFY məlumatları yoxlayır, məbləğləri dəqiq onluq hesabla tutuşdurur və sənədi yalnız sizin təsdiqinizdən sonra PDF, Excel, CSV və ya ERP formatına ixrac edir."),
          h("div.row", h("a.btn.primary.lg", { href: "#/register" }, "Pulsuz başla"), jump("how", "a.btn.lg", "Platformanı tanı")),
          h("div.facts", h("span", icon("check"), "Kart tələb olunmur"), h("span", icon("shield"), "İnsan təsdiqi olmadan ixrac yoxdur"), h("span", icon("database"), "Şirkətə ayrılmış iş sahəsi"))),
        preview()),
      h("section.lp-sec.alt", { id: "features" }, h("div.wrap",
        h("h2", "İki iş, iki ayrı yol"), h("p.sub", "Faktura hazırlamaq və gələn fakturanı yoxlamaq fərqli proseslərdir. Platformada onlar qarışmır: dashboard-da hansı işi görəcəyinizi seçirsiniz."),
        h("div.two-modes",
          h("div.mode.tint-mint", h("span.kind-dot.created", icon("filePlus")), h("h3", "Faktura yarat"),
            h("p", "Excel, CSV və ya əl ilə daxil edilən məlumatdan rekvizitləri, məhsulları və vergini şirkət bazası ilə uyğunlaşdıraraq faktura hazırlayır."),
            h("ul", h("li", "Sütunların avtomatik tanınması, sizin təsdiqinizlə"), h("li", "Məhsul və tərəfdaşların şirkət bazasından tapılması"),
              h("li", "Çatışmayan məlumat üçün sual — heç nə uydurulmur"), h("li", "Loqo ilə üç rəsmi və korporativ şablon"))),
          h("div.mode.tint-sky", h("span.kind-dot.verified", icon("fileCheck")), h("h3", "Fakturanı yoxla"),
            h("p", "PDF fakturalardan məlumatı çıxarır, hesablamaları, ƏDV-ni, təkrarları və risk siqnallarını yoxlayır. Orijinal fayl dəyişdirilmir."),
            h("ul", h("li", "Bir fayl və ya Pro planında 150-yə qədər toplu emal"), h("li", "Skan edilmiş sənədlər üçün OCR (Go və Pro)"),
              h("li", "Satınalma sifarişi (PO) ilə müqayisə"), h("li", "Hər fayl ayrıca: biri xətalıdırsa, digərləri davam edir")))))),
      h("section.lp-sec", { id: "how" }, h("div.wrap",
        h("h2", "Məlumatdan ixraca qədər"), h("p.sub", "Hər mərhələ görünəndir və hər qərar sizindir."),
        h("div.howto",
          h("div", h("b", "Yükləyin"), "Excel/CSV faylı, əl ilə daxiletmə və ya PDF faktura."),
          h("div", h("b", "Agentlər yoxlayır"), "Mapping, maliyyə, vergi, təkrar və ERP sahələri yoxlanılır."),
          h("div", h("b", "Faktura hazırlanır"), "Backend hesablayır, şablon və loqo tətbiq olunur."),
          h("div", h("b", "Siz təsdiqləyirsiniz"), "Təsdiq sənədin hash-inə bağlanır; dəyişiklik onu ləğv edir."),
          h("div", h("b", "İxrac edilir"), "PDF, Excel, CSV, XML və ya öz ERP konfiqurasiyanız.")))),
      h("section.lp-sec.alt", { id: "agents" }, h("div.wrap",
        h("h2", "Hər yoxlamanın cavabdeh agenti var"), h("p.sub", "Agentlərin statusu yalnız real işləmə hadisələrindən götürülür. Agent işləmirsə, onu «aktiv» göstərmirik."),
        h("div.agents-grid", [["Document Reader", "PDF mətnini və səhifələri oxuyur."], ["OCR Agent", "Skan edilmiş səhifələri tanıyır."],
          ["Data Extraction", "Rekvizit, sətir və yekunları çıxarır."], ["Data Mapping", "Sütunları və bazanı uyğunlaşdırır."],
          ["Financial Validator", "Miqdar × qiymət və yekunları dəqiq hesablayır."], ["Tax Validator", "Yalnız mənbəli vergi qaydalarını tətbiq edir."],
          ["Duplicate Guard", "Təkrar faktura və faylları tapır."], ["Risk Analyzer", "Qeyri-adi məbləğ və bank dəyişikliyini görür."],
          ["PO Comparator", "Fakturanı sifarişlə tutuşdurur."], ["Invoice Generator", "Sənədi və önizləməni yaradır."],
          ["ERP Mapping", "SAP/1C/Custom sahələrini xəritələyir."], ["Export Validator", "Təsdiqi və məcburi sahələri yoxlayır."]]
          .map(([n, d]) => h("div", h("b", n), d))))),
      h("section.lp-sec", h("div.wrap",
        h("h2", "İxrac və ERP"), h("p.sub", "Standart Excel, CSV, PDF və XSD ilə yoxlanılan XML hazırdır. SAP və 1C üçün universal format uydurmuruq: sizin sistem versiyanız və rəsmi import spesifikasiyanız əsasında sahə xəritəsi qurulur. Birbaşa ERP-yə göndərmə yalnız real API inteqrasiyası və icazələr qurulduqda aktivləşdirilə bilər."),
        h("div.chips", { style: { marginTop: "18px" } }, ["Standard Excel", "CSV", "PDF", "XML", "SAP (konfiqurasiya ilə)", "1C (konfiqurasiya ilə)", "Custom Template"].map((f) => h("span.chip", f))),
        h("p.small.muted", { style: { marginTop: "14px", maxWidth: "70ch" } }, "Yaradılan PDF kommersiya hesab-fakturasıdır. Rəsmi elektron qaimə-faktura tələb olunan hallarda sənəd vergi orqanının elektron sistemində ayrıca təqdim və imza edilməlidir.")) ),
      h("section.lp-sec.alt", { id: "plans" }, h("div.wrap", h("h2", "Free, Go və Pro"), h("p.sub", "Limitlər server tərəfindən yoxlanılır. Qiymətlər administrator tərəfindən təyin edilir."), plansBox)),
      h("section.lp-sec", h("div.wrap",
        h("h2", "Təhlükəsizlik"),
        h("div.grid.g3", { style: { marginTop: "24px" } },
          [["shield", "İş sahəsi izolyasiyası", "Hər sorğu iş sahəsinə görə yoxlanılır; başqa şirkətin məlumatı görünmür."],
           ["key", "Hesab təhlükəsizliyi", "Argon2 şifrə hash-i, HttpOnly cookie, CSRF qorunması, giriş limitləri, audit jurnalı."],
           ["lock", "Təsdiq və versiyalar", "Orijinal PDF dəyişdirilmir, hər redaktə yeni versiyadır, təsdiq sənədin hash-inə bağlıdır."]]
            .map(([ic, t, d]) => h("div.panel.panel-pad.stack-sm", h("span.kind-dot.agent", icon(ic)), h("h3", t), h("p.small.muted", d)))))),
      h("section.lp-sec.alt", { id: "faq" }, h("div.wrap", h("h2", "Tez-tez verilən suallar"),
        h("div", { style: { marginTop: "16px", maxWidth: "820px" } },
          [["Vergi dərəcələrini sistem özü bilirmi?", "Xeyr. Dərəcələr şirkətinizin vergi cədvəlindən götürülür; hər qayda üçün hüquqi mənbə, versiya və qüvvəyə minmə tarixi saxlanılır. Mənbəsi göstərilməyən qayda «qanuni standart» kimi təqdim edilmir."],
           ["AI məbləğləri hesablayır?", "Hesablamaları Python backend-i dəqiq onluq arifmetika ilə aparır. AI agentləri və chatbot nəticəni izah edir, rəqəmi özbaşına yaratmır."],
           ["Faktura avtomatik göndərilirmi?", "Xeyr. Heç bir sənəd sizin açıq təsdiqiniz olmadan ixrac edilmir; təsdiqdən sonra edilən istənilən dəyişiklik təsdiqi ləğv edir."],
           ["Chatbot məlumatlarımı hara göndərir?", "Chatbot aktiv edildikdə suallarınız və cavab üçün lazım olan iş sahəsi məlumatları Groq API-yə göndərilir. Bunun üçün əvvəlcə açıq razılığınız soruşulur."],
           ["Toplu yoxlama necə işləyir?", "Pro planında eyni anda 150 PDF yükləyə bilərsiniz. Fayllar növbəyə düşür, hər biri ayrıca emal olunur, uğursuz fayllar ayrıca göstərilir və yenidən cəhd edilə bilər."]]
            .map(([q, a]) => h("details.faq", h("summary", q, icon("down")), h("p", a))))))),
    h("footer.lp-foot.wrap", h("div.row.between", h("span", "© FAKTURA VERIFY"), h("span.row", h("a", { href: "#/login" }, "Daxil ol"), h("a", { href: "#/register" }, "Qeydiyyat")))));
  clear(root, page);
  try {
    const p = await get("/api/public/plans");
    clear(plansBox, p.plans.map((pl) => h("div.plan" + (pl.id === "go" ? ".featured" : ""),
      h("div.row.between", h("h3", pl.name), pl.id === "go" ? badge("Ən çox seçilən", "teal") : null),
      h("div.price", pl.id === "free" ? "0" : pl.price_monthly ? money(pl.price_monthly, p.currency || "") : h("span.small.muted", "Qiymət təyin edilməyib"),
        pl.id !== "free" && pl.price_monthly ? h("span.small.muted", " / ay") : null),
      h("ul", pl.highlights.map((x) => h("li", icon("check"), x))),
      h("a.btn" + (pl.id === "go" ? ".primary" : ""), { href: "#/register" }, pl.id === "free" ? "Pulsuz başla" : `${pl.name} ilə başla`))));
  } catch (e) { clear(plansBox, h("p.muted", "Planlar yüklənmədi.")); }
}
