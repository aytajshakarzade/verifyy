// Applies the last known theme before first paint (avoids a flash). The account setting is applied after login.
(function () {
  try {
    var t = localStorage.getItem("fv-theme") || "system";
    var night = t === "night" || (t === "system" && window.matchMedia("(prefers-color-scheme: dark)").matches);
    document.documentElement.setAttribute("data-theme", night ? "night" : "light");
  } catch (e) { document.documentElement.setAttribute("data-theme", "light"); }
})();
