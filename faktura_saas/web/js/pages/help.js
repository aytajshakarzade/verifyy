import { h, icon } from "../ui.js";
import { startTour } from "../tour.js";
import { openChat } from "./chat.js";

const GUIDES = [
  ["filePlus", "Excel-dən faktura yaratmaq", ["«Faktura yarat» → Excel/CSV faylını seçin.", "Sistemin təklif etdiyi sütun uyğunlaşdırmasını yoxlayın, «Sətirləri gətir» düyməsini basın.",
    "Alıcı və faktura rekvizitlərini tamamlayın (şirkət məlumatları avtomatik doldurulur).", "İxrac formatlarını seçin, AI yoxlamasını başladın, çatışmayan məlumatları daxil edin.",
    "Önizləmədə şablonu seçin, fakturanı təsdiqləyin və ixrac edin."]],
  ["fileCheck", "PDF fakturanı yoxlamaq", ["«Fakturanı yoxla» → PDF faylını atın (Pro planında 150 fayla qədər).", "Hər faylın statusu ayrıca göstərilir; uğursuz fayl üçün «Yenidən cəhd et».",
    "Nəticə səhifəsində orijinal PDF və çıxarılmış məlumatlar yan-yanadır; səhv oxunan sahəni düzəldib yenidən yoxlayın.", "Problem yoxdursa və ya səbəbi yazılıbsa, təsdiqləyin və Excel/CSV/ERP formatına ixrac edin."]],
  ["shield", "Vergi kodları necə işləyir", ["Sistem vergi dərəcəsi uydurmur. «Şirkət məlumatları → Vergi kodları» bölməsində kodu, dərəcəni, hüquqi mənbəni, versiyanı və qüvvəyə minmə tarixini daxil edin.",
    "Sətirdə vergi kodu göstərilməyibsə, ƏDV hesablanmır və bu barədə xəbərdarlıq verilir.", "Mənbəsi olmayan qayda fakturada «qanuni standart kimi təsdiqlənməyib» qeydi ilə istifadə olunur."]],
  ["link", "SAP / 1C ixracı (Pro)", ["İxrac mərkəzi → Custom şablonlar: ERP-nin idxal faylının başlıq sətrini yükləyin və sahələri uyğunlaşdırın.",
    "ERP konfiqurasiyası: sistem versiyası, konfiqurasiya, import üsulu və rəsmi spesifikasiyanın adı/versiyası məcburidir.", "Məcburi sütunları qeyd edin — boş qalarsa, ixrac bloklanır və səbəb göstərilir.",
    "Birbaşa ERP-yə göndərmə bu versiyada aktiv deyil: fayl hazırlanır və «göndərilməyi gözləyir» statusunda qalır."]],
  ["check", "Təsdiq və versiyalar", ["Hər redaktə yeni versiya yaradır və maliyyə hesablamaları yenidən aparılır.", "Təsdiq konkret versiyanın SHA-256 hash-inə bağlanır; sonrakı dəyişiklik təsdiqi avtomatik ləğv edir.",
    "Təsdiqlənməmiş və ya təsdiqdən sonra dəyişdirilmiş sənəd ixrac edilmir."]],
];
const FAQ = [
  ["Yaradılan PDF rəsmi e-qaimə-fakturadır?", "Xeyr. Bu kommersiya hesab-fakturasıdır. Rəsmi elektron qaimə-faktura vergi orqanının elektron sistemində ayrıca təqdim və imza tələb edir."],
  ["Niyə skan edilmiş PDF-də sahələr boşdur?", "OCR Go və Pro planlarındadır. Aşağı etibarlılıqla oxunan dəyərlər uydurulmur — onları əl ilə düzəldin."],
  ["Limit dolduqda nə olur?", "Server yeni əməliyyatı qəbul etmir və hansı plan lazım olduğunu göstərir. Mövcud sənədlərə baxış və ixrac davam edir."],
  ["Chatbot fakturamı təsdiq edə bilərmi?", "Xeyr. Chatbot yalnız oxuyur və izah edir; təsdiq və ixrac yalnız sizin əməliyyatınızla olur."],
];

export function renderHelp(ctx) {
  ctx.main.append(h("div.page-head", h("div", h("h1", "Kömək mərkəzi"), h("p", "Əsas iş axınları üzrə qısa bələdçilər.")),
    h("div.row.actions", h("button.btn", { type: "button", on: { click: () => startTour(true) } }, icon("play", "sm"), "Məhsul turu"), h("button.btn.primary", { type: "button", on: { click: () => openChat() } }, icon("message", "sm"), "Chatbot-dan soruş"))),
  h("div.grid.g2", GUIDES.map(([ic, t, steps]) => h("section.panel.panel-pad.stack-sm", h("div.row", h("span.kind-dot.created", icon(ic, "sm")), h("h3", t)),
    h("ol.small", { style: { margin: 0, paddingLeft: "20px", lineHeight: 1.7, color: "var(--ink-2)" } }, steps.map((s) => h("li", s)))))),
  h("section.panel.panel-pad", { style: { marginTop: "16px" } }, h("h2", "Suallar"), FAQ.map(([q, a]) => h("details.faq", h("summary", q, icon("down")), h("p", a)))),
  h("p.small.muted", { style: { marginTop: "16px" } }, "Texniki sənədlər layihə qovluğundadır: README.md, SETUP.md, ARCHITECTURE.md, AI-AGENTS.md, ERP-INTEGRATION.md, BILLING-SETUP.md."));
}
