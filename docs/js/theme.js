/* Light / dark (UX_IDEAS rec 10).

   tokens.css has always shipped a `.ledger-light` newsprint variant; this is
   what finally applies it. The choice is made twice, on purpose:

   - an inline script in each page's <head> picks the theme before first paint
     (the reader's stored choice, else `prefers-color-scheme`), so a light
     reader never sees a dark flash while the modules load;
   - this module wires the Dark / Light control, stores an explicit choice, and
     keeps following the system setting for anyone who has not made one.

   Standalone: no imports, nothing imports it, and it runs on both pages. Keep
   the storage key and class in step with the inline scripts. */

const KEY = "theme";
const root = document.documentElement;
const sys = matchMedia("(prefers-color-scheme: light)");

const stored = () => { try { return localStorage.getItem(KEY); } catch { return null; } };

function apply(light) {
  root.classList.toggle("ledger-light", light);
  document.querySelectorAll("#theme-seg button").forEach((b) => {
    const on = (b.dataset.theme === "light") === light;
    b.classList.toggle("active", on);
    b.setAttribute("aria-pressed", String(on));
  });
}

document.querySelectorAll("#theme-seg button").forEach((b) =>
  b.addEventListener("click", () => {
    try { localStorage.setItem(KEY, b.dataset.theme); } catch { /* private mode: this visit only */ }
    apply(b.dataset.theme === "light");
  })
);

// no stored choice: the system setting is the choice, including when it flips at dusk
sys.addEventListener("change", (e) => { if (!stored()) apply(e.matches); });

apply(root.classList.contains("ledger-light"));
