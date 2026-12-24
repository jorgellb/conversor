// Prepara una página de internet antes de imprimirla o fotografiarla (D-414). Gotenberg lo evalúa cada décima de segundo
// (`waitForExpression`) hasta que devuelve `true`: la primera vez empieza el trabajo y las demás dicen si ha acabado.
// `limpiar`: sin avisos de cookies ni barras que se repiten en cada hoja. `recorrer`: baja por la página para que cargue todo.
// `hojas`: el resultado va en hojas de papel y no en una imagen.
// oxlint-disable-next-line no-unused-vars -- la llama `browser_fields` (web_a_pdf.py), que envuelve este archivo
function prepararPagina(o) {
  const KEY = "__preparada";
  if (window[KEY] !== undefined) return window[KEY] === true;
  window[KEY] = false;

  const began = Date.now();
  const within = (ms) => Date.now() - began < ms;
  const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const root = document.documentElement;
  // Con marcas y una hoja de estilos: muchas webs reescriben el `style` de su cabecera cada vez que la página se mueve.
  const MARK = "data-conversor";
  const RULES = {
    fuera: "display: none",
    suelto: "position: relative; inset: auto",
    arriba: "position: absolute; overflow-x: clip", // fija no ensanchaba la página
    entero: "position: static; height: auto; max-height: none; overflow: visible",
    abierto: "height: auto; max-height: none; overflow: visible",
    "partible-block": "display: block",
    "partible-flex": "display: flex",
    "partible-grid": "display: grid",
  };
  const sheet = Object.entries(RULES)
    .map(([name, rule]) => `[${MARK}~="${name}"][${MARK}] { ${rule.replaceAll(";", " !important;")} !important }`)
    .join("\n");
  const styled = new WeakSet();
  const mark = (el, name) => {
    const where = el.getRootNode();
    if (!styled.has(where)) {
      // Construida y no en un <style>: la política de seguridad de muchas webs (CSP) no deja añadir uno.
      const rules = new CSSStyleSheet();
      rules.replaceSync(sheet);
      where.adoptedStyleSheets = [...where.adoptedStyleSheets, rules];
      styled.add(where);
    }
    const now = (el.getAttribute(MARK) || "").split(" ").filter(Boolean);
    if (!now.includes(name)) el.setAttribute(MARK, [...now, name].join(" "));
  };
  const hide = (el) => mark(el, "fuera");

  // Los gestores de consentimiento más usados; el resto se reconoce por lo que dice y por flotar sobre la página.
  const CONSENT = [
    "#onetrust-consent-sdk",
    "#didomi-host",
    "#CybotCookiebotDialog",
    "#CybotCookiebotDialogBodyUnderlay",
    ".qc-cmp2-container",
    "[id^='sp_message_container']",
    "#usercentrics-root",
    "#usercentrics-cmp-ui",
    ".fc-consent-root",
    "#truste-consent-track",
    ".truste_overlay",
    ".truste_box_overlay",
    "#cookiescript_injected",
    "#cookiescript_injected_wrapper",
    ".cmplz-cookiebanner",
    ".cky-consent-container",
    ".cky-overlay",
    ".osano-cm-window",
    "#iubenda-cs-banner",
    ".klaro",
    "#tarteaucitronRoot",
    "#cmpbox",
    "#cmpbox2",
    "#cmpwrapper",
    "#cookie-law-info-bar",
    ".cc-window",
    "#axeptio_overlay",
    "#BorlabsCookieBox",
    "#moove_gdpr_cookie_info_bar",
    "#shopify-pc__banner",
    ".termly-styles-root",
    "#hs-eu-cookie-confirmation",
    "#gdpr-cookie-message",
    "#cookie-notice",
    "#cookieChoiceInfo",
  ].join(",");
  const ABOUT_CONSENT = /cookie|consentimiento|\bconsent\b|\bgdpr\b|\brgpd\b/i;
  const ACCEPT =
    /^(?:s[ií],? )?(?:acepto|aceptar|accept|agree|i agree|de acuerdo|permitir|allow|entendido|got it|rechazar|reject|ok$)/i;
  const WALL = /suscr[ií]b|suscripci[oó]n|subscri|reg[ií]str|inicia(?:r)? sesi[oó]n|\bsign (?:in|up)\b|\blog ?in\b/i;

  /** Todo lo que hay en la página, también dentro de los componentes con su propio árbol. */
  const everything = () => {
    const found = [];
    const walk = (from) => {
      for (const el of from.querySelectorAll("*")) {
        if (found.length > 40_000) return;
        found.push(el);
        if (el.shadowRoot) walk(el.shadowRoot);
      }
    };
    walk(document);
    return found;
  };
  const words = (el) => (el.innerText || el.textContent || "").trim();

  /** Cookies fuera: se ocultan, no se aceptan. Devuelve si había alguno. */
  const withoutConsent = () => {
    let found = false;
    for (const el of document.querySelectorAll(CONSENT)) {
      hide(el);
      found = true;
    }
    // Los que no flotan, metidos en la propia página: el recuadro más pequeño que habla de cookies y tiene su botón.
    for (const button of document.querySelectorAll(
      "button, [role='button'], input[type='button'], input[type='submit'], a",
    )) {
      if (!ACCEPT.test((button.innerText || button.value || "").trim()) || !button.getClientRects().length) continue;
      let box = button.parentElement;
      while (box && box !== document.body && !ABOUT_CONSENT.test(words(box).replace(words(button), "")))
        box = box.parentElement;
      const notice = (el) =>
        el && el !== document.body && words(el).length < 2500 && !el.querySelector("h1, article, main");
      if (!notice(box)) continue;
      // El título y el texto suelen ir en cajas hermanas: se sube mientras lo de alrededor siga hablando de cookies.
      for (let up = box.parentElement; notice(up); up = up.parentElement) {
        const around = words(up).replace(words(box), "").trim();
        if (around && !ABOUT_CONSENT.test(around)) break;
        box = up;
      }
      hide(box);
      found = true;
    }
    return found;
  };

  /** Una web que se mueve dentro de un recuadro (documentación, aplicaciones) solo imprimiría la primera pantalla. */
  const unfold = () => {
    if (root.scrollHeight > innerHeight * 1.3) return;
    let inner = null;
    for (const el of document.body.querySelectorAll("*")) {
      if (
        el.scrollHeight < el.clientHeight * 1.3 ||
        el.clientWidth < innerWidth * 0.5 ||
        el.clientHeight < innerHeight * 0.4
      )
        continue;
      if (!/auto|scroll/.test(getComputedStyle(el).overflowY)) continue;
      if (!inner || el.scrollHeight > inner.scrollHeight) inner = el;
    }
    for (let el = inner; el; el = el.parentElement) mark(el, "abierto");
  };

  /** Una caja `inline-*` no se parte entre hojas: si es más alta que lo que queda, salta entera y deja la hoja en blanco. */
  const breakable = () => {
    for (const el of document.body.querySelectorAll("*")) {
      const [, kind] = /^inline-(block|flex|grid)$/.exec(getComputedStyle(el).display) || [];
      if (!kind || el.offsetHeight < 400 || !el.parentElement) continue;
      if (el.offsetWidth > el.parentElement.clientWidth * 0.6) mark(el, `partible-${kind}`);
    }
  };

  /** Lo que flota sobre la página. Al imprimir, Chrome lo repite en todas las hojas y tapa el texto. */
  const settle = (hadConsent) => {
    const all = words(document.body).length || 1;
    const floating = [];
    for (const el of everything()) {
      const style = getComputedStyle(el);
      if (style.position === "sticky") mark(el, "suelto");
      else if (style.position === "fixed") floating.push([el, style]);
    }
    const seen = floating.map(([el, style]) => {
      const box = el.getBoundingClientRect();
      const text = words(el);
      const inside = box.right > 1 && box.bottom > 1 && box.left < innerWidth - 1 && box.top < innerHeight - 1; // los menús esperan fuera
      const drawn =
        inside && style.display !== "none" && style.visibility !== "hidden" && box.width > 0 && box.height > 0;
      const covers = drawn && box.width > innerWidth * 0.7 && box.height > innerHeight * 0.7;
      const consent = ABOUT_CONSENT.test(text) && text.length < 8000;
      return { el, box, text, drawn, covers, consent, main: text.length > all * 0.4 && !consent };
    });
    // Un muro de registro o de suscripción se queda como está: no nos toca quitarlo.
    const wall = seen.some((f) => f.covers && !f.consent && !f.main && WALL.test(f.text));
    if (wall) return;
    for (const { el, box, text, drawn, covers, consent, main } of seen) {
      if (main) mark(el, "entero");
      else if (!drawn || consent) hide(el);
      else if (covers) {
        if (!text || hadConsent) hide(el);
      } else if (box.top < innerHeight * 0.25 && box.width > innerWidth * 0.5 && box.height < innerHeight * 0.5)
        mark(el, "arriba"); // la cabecera, una vez y arriba
      else hide(el); // botones flotantes, barras de abajo, chats
    }
    for (const el of document.querySelectorAll("[role='dialog'], [aria-modal='true'], dialog[open]"))
      if (ABOUT_CONSENT.test(words(el)) && words(el).length < Math.min(8000, all * 0.4)) hide(el);
    // Con un aviso abierto, muchas webs dejan la página sin movimiento y cortada por la primera pantalla.
    for (const el of [root, document.body]) {
      const style = getComputedStyle(el);
      if (style.position === "fixed") mark(el, "entero");
      else if (/hidden|clip/.test(style.overflowY)) mark(el, "abierto");
    }
  };

  /** Baja por la página como quien la lee: así aparecen las fotos y los bloques que esperan a ser vistos. */
  const visit = async () => {
    for (const el of document.querySelectorAll("img[loading='lazy'], iframe[loading='lazy']")) el.loading = "eager";
    // Una portada sin fin sigue creciendo: se baja hasta donde llegaba al abrirla, y algo más.
    const end = root.scrollHeight * 1.5 + innerHeight * 4;
    const step = Math.max(300, innerHeight * 0.9);
    for (let y = 0; y < Math.min(end, root.scrollHeight) && within(12_000); y += step) {
      scrollTo({ top: y, behavior: "instant" });
      await wait(40);
    }
    scrollTo({ top: 0, behavior: "instant" });
  };

  const loaded = async () => {
    const pending = () => Array.from(document.images).some((img) => !img.complete && img.getClientRects().length);
    while (pending() && within(20_000)) await wait(100);
    if (document.fonts) await Promise.race([document.fonts.ready, wait(2000)]);
  };

  (async () => {
    let consent = false;
    if (o.limpiar) consent = withoutConsent();
    if (o.recorrer) {
      unfold();
      await visit();
      await loaded();
    }
    if (o.limpiar) {
      await wait(150); // que la página acabe de reaccionar a la vuelta arriba
      consent = withoutConsent() || consent;
      settle(consent);
    }
    if (o.hojas) breakable();
    await wait(100);
  })()
    .catch(() => {})
    .finally(() => {
      window[KEY] = true;
    });
  return false;
}
