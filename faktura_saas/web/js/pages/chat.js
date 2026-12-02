import { get, post, del, patch, setSession, state } from "../api.js";
import { h, icon, clear, toast, empty, ago, confirmDialog } from "../ui.js";

const EXAMPLES = ["Bu Excel faylını fakturaya çevir.", "Bu fakturada hansı məlumatlar çatışmır?", "Hansı fakturalarım təsdiq gözləyir?",
  "Son fakturanın yekununu necə hesabladın?", "Bu ay neçə faktura yaratmışam?", "SAP üçün hansı məlumatlar lazımdır?"];
let drawer = null;

function chatPanel({ compact }) {
  let convId = null;
  const msgs = h("div.msgs", { role: "log", "aria-live": "polite" });
  const area = h("div.drawer-body");
  const ta = h("textarea", { rows: 1, placeholder: "Sualınızı yazın…", "aria-label": "Mesaj", maxlength: 2000 });
  const sendBtn = h("button.btn.primary.icon", { type: "button", "aria-label": "Göndər" }, icon("send"));
  const usage = h("span.tiny.muted");
  const foot = h("div.drawer-foot.stack-sm", h("div.composer", ta, sendBtn), usage);
  const root = h("div", { style: { display: "flex", flexDirection: "column", height: "100%", minHeight: 0 } }, area, foot);

  async function init() {
    clear(area, h("div.skel", { style: { height: "60px" } }));
    const st = await get("/api/chat/status");
    usage.textContent = `Bu ay: ${st.usage.used} / ${st.usage.limit} mesaj`;
    if (!st.configured) {
      foot.hidden = true;
      clear(area, empty("message", "AI chatbot konfiqurasiya edilməyib", st.message + " Administrator GROQ_API_KEY təyin etdikdən sonra chatbot aktivləşəcək."));
      return;
    }
    foot.hidden = false;
    if (!st.consent) {
      const btn = h("button.btn.primary", { type: "button", on: { click: async () => { const s = await patch("/api/auth/profile", { ai_data_consent: true }); setSession(s); init(); } } }, "Razıyam, chatbot-u aktivləşdir");
      clear(area, h("div.stack", h("div.lock-card", icon("shield", "lg"), h("div", h("b", "Groq-a məlumat ötürülməsi"), h("p.small", { style: { marginTop: "6px" } }, st.data_notice))), btn,
        h("p.tiny.muted", "Razılığı istənilən vaxt Tənzimləmələr → AI & Chatbot bölməsində geri götürə bilərsiniz.")));
      foot.hidden = true;
      return;
    }
    showWelcome();
  }
  function showWelcome() {
    clear(area, h("div.stack", h("p.small.muted", "Chatbot yalnız bu iş sahəsinin məlumatlarını görür, rəqəmləri backend-dən götürür və fakturanı təsdiq və ya ixrac edə bilməz."),
      h("div.chips", EXAMPLES.map((q) => h("button.chip", { type: "button", on: { click: () => send(q) } }, q)))), msgs);
  }
  function bubble(role, text, meta) {
    const acts = (meta && meta.actions) || [];
    return h("div.msg." + role, text, acts.length ? h("div.acts", acts.map((a) => h("a.btn.sm", { href: a.href, on: { click: () => drawer && compact && drawer.close() } }, a.label))) : null);
  }
  async function send(text) {
    text = (text || ta.value).trim();
    if (!text) return;
    ta.value = "";
    if (!area.contains(msgs)) area.append(msgs);
    msgs.append(bubble("user", text));
    const typing = h("div.msg.assistant", h("span.skel", { style: { display: "inline-block", width: "120px", height: "12px" } }));
    msgs.append(typing); area.scrollTop = area.scrollHeight;
    sendBtn.disabled = true;
    try {
      const r = await post("/api/chat/send", { message: text, conversation_id: convId });
      convId = r.conversation_id;
      typing.replaceWith(bubble("assistant", r.reply, r));
      usage.textContent = `Bu ay: ${r.usage.used} / ${r.usage.limit} mesaj`;
    } catch (e) {
      typing.replaceWith(h("div.msg.assistant", { style: { color: "var(--err)" } }, e.message));
      if (e.code === "consent_required") init();
    } finally { sendBtn.disabled = false; area.scrollTop = area.scrollHeight; ta.focus(); }
  }
  async function openConversation(id) {
    const c = await get("/api/chat/conversations/" + id);
    convId = c.id; clear(msgs, c.messages.map((m) => bubble(m.role, m.content, m.meta))); clear(area, msgs); area.scrollTop = area.scrollHeight;
  }
  function reset() { convId = null; clear(msgs); showWelcome(); }
  sendBtn.addEventListener("click", () => send());
  ta.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } });
  return { root, init, openConversation, reset };
}

export function mountChatDrawer() {
  document.querySelector(".drawer.chat")?.remove();
  const panel = chatPanel({ compact: true });
  const el = h("aside.drawer.chat", { role: "dialog", "aria-label": "AI Chatbot", "aria-hidden": "true" },
    h("div.drawer-head", h("span.kind-dot.agent", icon("sparkle", "sm")), h("b.grow", "AI köməkçi"),
      h("button.btn.ghost.sm", { type: "button", on: { click: () => panel.reset() } }, "Yeni söhbət"),
      h("a.btn.ghost.icon.sm", { href: "#/chat", "aria-label": "Tam səhifədə aç", on: { click: () => close() } }, icon("arrow")),
      h("button.btn.ghost.icon.sm", { type: "button", "aria-label": "Bağla", on: { click: () => close() } }, icon("x"))),
    panel.root);
  document.body.appendChild(el);
  let inited = false;
  function open() { el.classList.add("open"); el.setAttribute("aria-hidden", "false"); if (!inited) { panel.init(); inited = true; } setTimeout(() => el.querySelector("textarea")?.focus(), 250); }
  function close() { el.classList.remove("open"); el.setAttribute("aria-hidden", "true"); }
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && el.classList.contains("open")) close(); });
  drawer = { open, close };
}
export function openChat() { if (!drawer) mountChatDrawer(); drawer.open(); }

export async function renderChatPage(ctx) {
  const { main } = ctx;
  const panel = chatPanel({ compact: false });
  const list = h("div.list");
  main.append(h("div.page-head", h("div", h("h1", "AI Chatbot"), h("p", "Faktura yaratmaq, Excel strukturu, yoxlama nəticələri, statistika və plan limitləri barədə sual verin."))),
    h("div.grid.chat-layout", { style: { alignItems: "start" } },
      h("section.panel", h("div.panel-head", h("h3", "Söhbətlər"), h("button.btn.sm", { type: "button", on: { click: () => panel.reset() } }, icon("plus", "sm"), "Yeni")), list),
      h("section.panel", { style: { height: "min(72vh, 760px)", display: "flex", flexDirection: "column" } }, panel.root)));
  panel.init();
  async function loadList() {
    const r = await get("/api/chat/conversations");
    clear(list, r.items.length ? r.items.map((c) => h("div.list-item", h("button.btn.ghost.sm.grow", { type: "button", style: { justifyContent: "flex-start", overflow: "hidden" }, on: { click: () => panel.openConversation(c.id) } }, c.title || "Söhbət"),
      h("button.btn.ghost.icon.sm", { type: "button", "aria-label": "Sil", on: { click: async () => { if (await confirmDialog("Söhbəti sil", c.title, "Sil", true)) { await del("/api/chat/conversations/" + c.id); loadList(); } } } }, icon("trash"))))
      : h("p.small.muted", { style: { padding: "14px 20px" } }, "Söhbət yoxdur."));
  }
  loadList();
}
