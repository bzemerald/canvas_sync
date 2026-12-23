// Light or dark and the scheme's three colors, as this window last had them (src/lib/appearance.ts
// remembers them), before the page is first drawn: the app's own script takes a moment to load,
// and until then the page would be as the system is, not as chosen.
(function () {
  try {
    var kept = JSON.parse(localStorage.getItem("pref:appearance") || "{}");
    var dark = kept.mode === "dark" || (kept.mode !== "light" && matchMedia("(prefers-color-scheme: dark)").matches);
    var root = document.documentElement;
    var seeds = (kept.seeds || {})[dark ? "dark" : "light"];
    if (!seeds) return; // (never chosen here: index.css's own, as the system is)
    root.dataset.mode = dark ? "dark" : "light";
    for (var k in seeds) if (/^#[0-9a-f]{6}$/i.test(seeds[k])) root.style.setProperty("--" + k, seeds[k]);
  } catch (e) {
    /* nothing remembered: as the system is */
  }
})();
