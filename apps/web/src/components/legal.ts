// Textos legales base (RGPD, LSSI-CE). Los datos entre corchetes los aporta el propietario (0.1) y los revisa un profesional.
/**
 * Cada bloque es un titular «## Título {#ancla}» o un párrafo. Dentro de los párrafos, «[texto](destino)» es un enlace:
 * `https://…`, `mailto:…` o `@clave#ancla` (una página del sitio, `@cuenta#privacidad`). `email` llega ya como enlace.
 * Las anclas son las mismas en los dos idiomas, para enlazar un apartado desde otras páginas (D-304).
 */
type Page = { title: string; description: string; body: (product: string, email: string) => string[] };

// El titular es un autónomo (D-273): nombre, NIF y domicilio, sin datos registrales.
const OWNER = "[Nombre y apellidos del titular] · NIF [NIF] · [Domicilio]";
const OWNER_EN = "[Owner's full name] · Tax ID [NIF] · [Address]";

export const LEGAL: Partial<Record<string, Record<"es" | "en", Page>>> = {
  privacidad: {
    es: {
      title: "Política de privacidad",
      description: "Qué datos tratamos, para qué, cuánto tiempo los guardamos y cómo ejercer tus derechos.",
      body: (p, email) => [
        `## Responsable {#responsable}`,
        `${OWNER}. Contacto para protección de datos: ${email}.`,
        `## Qué datos tratamos y para qué {#datos}`,
        `Archivos que subes a las herramientas de servidor: solo para hacer la tarea que pides. Se borran automáticamente al vencer el plazo de tu plan (1 hora sin cuenta y 24 horas con cuenta; con cuenta puedes pedir menos en «[Mi cuenta](@cuenta#privacidad)») y nadie los revisa. Las herramientas marcadas «Tu archivo no sale de tu dispositivo» funcionan en tu navegador y no nos envían el archivo.`,
        `Cuenta: correo, nombre y contraseña cifrada para darte acceso, historial de tareas (solo metadatos: herramienta, fecha, tamaño y estado), herramientas favoritas y recientes, pases comprados y, de cada sesión abierta, la dirección IP y el navegador, para que reconozcas tus dispositivos y puedas cerrarla; se borra al cerrarla o al caducar.`,
        `Pagos: los gestiona PayPal (PayPal (Europe) S.à r.l. et Cie, S.C.A.), con tu cuenta de PayPal o con tarjeta a través de PayPal; no vemos ni guardamos los datos de tu tarjeta. Guardamos el pedido, el correo que nos da PayPal y la factura, y los datos de facturación que añadas (nombre, NIF y dirección).`,
        `Seguridad y prevención del abuso: dirección IP resumida (cifrada con una clave) y la comprobación de Cloudflare Turnstile.`,
        `Herramientas de IA (marcadas «Beta»): solo si las usas y después de aceptar el aviso, el texto del documento se envía a un modelo de IA a través de OpenRouter. Guardamos el texto extraído y el resultado mientras duran tus archivos, para no repetir peticiones, y de cada petición solo el modelo, los tokens, el tiempo y el resultado (nunca el contenido). Las herramientas de firma, certificados, contactos, calendario y correo no envían nada a la IA.`,
        `## Base legal {#base-legal}`,
        `Ejecución del servicio que pides (art. 6.1.b RGPD), obligaciones legales de facturación (art. 6.1.c), consentimiento para las herramientas de IA (art. 6.1.a, que puedes retirar dejando de usarlas) e interés legítimo en la seguridad del servicio (art. 6.1.f).`,
        `## Encargados y transferencias {#encargados}`,
        `Proveedor del servidor en la Unión Europea, Cloudflare (red y antiabuso), PayPal (pagos, responsable de sus propios tratamientos) y el proveedor de correo. Si alguno trata datos fuera del EEE, lo hace con cláusulas contractuales tipo.`,
        `IA: OpenRouter (Estados Unidos) y los proveedores de modelos a los que dirige cada petición, que pueden estar fuera de la Unión Europea. Solo usamos proveedores que declaran no recoger los datos para entrenar (data_collection «deny»), aunque pueden conservarlos un tiempo según su política. Políticas: [openrouter.ai/privacy](https://openrouter.ai/privacy) y la de cada proveedor, enlazada desde [openrouter.ai](https://openrouter.ai).`,
        `## Conservación {#conservacion}`,
        `Archivos, texto extraído para la IA y sus resultados: el plazo indicado arriba. Registro de peticiones de IA (sin contenido) y uso diario: 90 días. Cuenta: mientras no la borres. Facturas: el plazo que exige la ley. Copias de seguridad: se rotan en un máximo de 6 meses.`,
        `## Tus derechos {#derechos}`,
        `Acceso, rectificación, supresión, oposición, limitación y portabilidad escribiendo a ${email}. Desde «[Mi cuenta](@cuenta#privacidad)» puedes descargar tus datos y borrar tu cuenta. También puedes reclamar ante la Agencia Española de Protección de Datos ([aepd.es](https://www.aepd.es)).`,
        `## Cookies y datos en tu navegador {#cookies}`,
        `${p} solo usa cookies técnicas para mantener la sesión iniciada. No usamos cookies de publicidad ni de analítica de terceros.`,
        `Además, en tu navegador se guardan las preferencias de cada herramienta (calidad, formato, idioma; nunca contraseñas), las favoritas y recientes, los borradores de Escribir PDF y de Mermaid y, si usas Crear factura, tus datos de emisor, tus clientes y la numeración. No nos llegan, salvo las favoritas y recientes si tienes cuenta. Sin cuenta se guarda también una clave anónima de 24 horas para aplicar los límites de uso. Puedes borrarlo todo en los ajustes del navegador, en los datos de este sitio.`,
      ],
    },
    en: {
      title: "Privacy policy",
      description: "What data we process, why, how long we keep it and how to exercise your rights.",
      body: (p, email) => [
        `## Controller {#responsable}`,
        `${OWNER_EN}. Data protection contact: ${email}.`,
        `## What we process and why {#datos}`,
        `Files you upload to server tools: only to carry out the task you request. They are deleted automatically when your plan's time limit expires (1 hour without an account, 24 hours with one; with an account you can ask for less in “[My account](@cuenta#privacidad)”) and nobody looks at them. Tools marked “Your file never leaves your device” run in your browser and never send us the file.`,
        `Account: email, name and hashed password to give you access, task history (metadata only: tool, date, size and status), favourite and recent tools, the passes you buy and, for each open session, its IP address and browser, so you can recognise your devices and sign them out; it is deleted when the session is closed or expires.`,
        `Payments: handled by PayPal (PayPal (Europe) S.à r.l. et Cie, S.C.A.), with your PayPal account or by card through PayPal; we never see or store your card details. We keep the order, the email PayPal gives us and the invoice, plus any billing details you add (name, tax ID and address).`,
        `Security and abuse prevention: a keyed hash of your IP address and the Cloudflare Turnstile check.`,
        `AI tools (marked “Beta”): only if you use them and after you accept the notice, the document's text is sent to an AI model through OpenRouter. We keep the extracted text and the result while your files last, so requests are not repeated, and for each request only the model, tokens, time and outcome (never the content). Signature, certificate, contact, calendar and email tools never send anything to AI.`,
        `## Legal basis {#base-legal}`,
        `Performance of the service you request (Art. 6(1)(b) GDPR), legal invoicing obligations (Art. 6(1)(c)), consent for the AI tools (Art. 6(1)(a), which you can withdraw by no longer using them) and legitimate interest in keeping the service secure (Art. 6(1)(f)).`,
        `## Processors and transfers {#encargados}`,
        `Server provider in the European Union, Cloudflare (network and anti-abuse), PayPal (payments, controller of its own processing) and the email provider. Any processing outside the EEA relies on standard contractual clauses.`,
        `AI: OpenRouter (United States) and the model providers each request is routed to, which may be outside the European Union. We only use providers that state they do not collect data for training (data_collection “deny”), although they may keep it for a while according to their policy. Policies: [openrouter.ai/privacy](https://openrouter.ai/privacy) and each provider's own, linked from [openrouter.ai](https://openrouter.ai).`,
        `## Retention {#conservacion}`,
        `Files, text extracted for AI and its results: the period above. AI request log (no content) and daily usage: 90 days. Account: until you delete it. Invoices: as long as the law requires. Backups: rotated within 6 months at most.`,
        `## Your rights {#derechos}`,
        `Access, rectification, erasure, objection, restriction and portability by writing to ${email}. From “[My account](@cuenta#privacidad)” you can download your data and delete your account. You may also complain to the Spanish Data Protection Agency ([aepd.es](https://www.aepd.es)).`,
        `## Cookies and data in your browser {#cookies}`,
        `${p} only uses technical cookies to keep you signed in. We do not use advertising or third-party analytics cookies.`,
        `Your browser also keeps your preferences for each tool (quality, format, language; never passwords), your favourite and recent tools, the drafts of Write PDF and Mermaid and, if you use Create invoice, your issuer details, your clients and the numbering. We do not receive any of it, except favourite and recent tools if you have an account. Without an account, an anonymous 24-hour key is also kept to apply the usage limits. You can delete all of it in your browser settings, under this site's data.`,
      ],
    },
  },
  terminos: {
    es: {
      title: "Términos de uso",
      description: "Condiciones de uso de las herramientas, de la cuenta y del pase de 24 horas.",
      body: (p, email) => [
        `## Servicio {#servicio}`,
        `${p} ofrece herramientas para trabajar con PDF y convertir archivos. Las herramientas ligeras son gratuitas, con límites diarios. Las que usan mucha potencia de servidor (las marcadas «Pase 24 h») necesitan el pase de 24 horas.`,
        `## Uso aceptable {#uso}`,
        `No subas contenido ilícito ni archivos sobre los que no tengas derechos, no intentes saltarte los límites ni atacar el servicio. Podemos bloquear el acceso ante un uso abusivo.`,
        `## Tus archivos {#archivos}`,
        `Sigues siendo el titular de tus archivos. Solo los tratamos para hacer la tarea y se borran al vencer el plazo de tu plan. Guarda tus resultados: no hacemos copia de ellos.`,
        `## Pase de 24 horas {#pase}`,
        `El pase cuesta 1 € (IVA incluido) y da acceso a todas las herramientas avanzadas durante 24 horas desde el pago, con los límites ampliados que se indican en «[Precios](@precios#comparar)». Es un pago único: no es una suscripción y no se renueva. Si compras otro con uno activo, el nuevo empieza cuando acaba el anterior.`,
        `Se paga solo con PayPal (cuenta de PayPal o tarjeta a través de PayPal) y hace falta una cuenta. La factura queda en «[Mi cuenta](@cuenta#compras)»; si añades nombre, NIF y dirección antes de pagar, es completa.`,
        `Desistimiento: el pase es un contenido digital que se presta en cuanto pagas. Al comprarlo das tu consentimiento expreso para que empiece de inmediato y aceptas que pierdes el derecho de desistimiento (art. 103.m del Texto refundido de la Ley General para la Defensa de los Consumidores y Usuarios). Si el servicio no ha funcionado por causa nuestra, te devolvemos el importe.`,
        `## Responsabilidad {#responsabilidad}`,
        `Hacemos lo posible por que las herramientas funcionen bien, pero revisa el resultado antes de usarlo para algo importante. No respondemos de pérdidas indirectas salvo dolo o culpa grave.`,
        `## Contacto y ley aplicable {#ley}`,
        `Escríbenos a ${email}. Se aplica la ley española; si eres consumidor, mantienes los derechos y tribunales que te reconoce la ley de tu residencia.`,
      ],
    },
    en: {
      title: "Terms of use",
      description: "Terms of use for the tools, the account and the 24-hour pass.",
      body: (p, email) => [
        `## Service {#servicio}`,
        `${p} provides tools to work with PDFs and convert files. Light tools are free, with daily limits. The ones that use a lot of server power (marked “24-hour pass”) need the 24-hour pass.`,
        `## Acceptable use {#uso}`,
        `Do not upload unlawful content or files you have no rights to, and do not try to bypass the limits or attack the service. We may block access in case of abuse.`,
        `## Your files {#archivos}`,
        `You keep ownership of your files. We only process them to carry out the task and they are deleted when your plan's time limit expires. Keep your results: we do not back them up.`,
        `## 24-hour pass {#pase}`,
        `The pass costs €1 (VAT included) and gives access to every advanced tool for 24 hours from payment, with the higher limits listed under “[Pricing](@precios#comparar)”. It is a one-off payment: not a subscription, and it does not renew. If you buy another while one is active, the new one starts when the current one ends.`,
        `It is paid only with PayPal (PayPal account or card through PayPal) and requires an account. The invoice stays in “[My account](@cuenta#compras)”; if you add your name, tax ID and address before paying, it is a full invoice.`,
        `Withdrawal: the pass is digital content supplied as soon as you pay. By buying it you expressly consent to it starting immediately and accept that you lose the right of withdrawal (Art. 103(m) of the Spanish consumer protection act). If the service did not work because of us, we refund you.`,
        `## Liability {#responsabilidad}`,
        `We do our best to make the tools work well, but check the result before relying on it for anything important. We are not liable for indirect losses except in cases of wilful misconduct or gross negligence.`,
        `## Contact and governing law {#ley}`,
        `Write to ${email}. Spanish law applies; consumers keep the rights and courts granted by the law of their place of residence.`,
      ],
    },
  },
  avisoLegal: {
    es: {
      title: "Aviso legal",
      description: "Quién es el titular de la web y cómo ponerse en contacto.",
      body: (p, email) => [
        `En cumplimiento de la Ley 34/2002 de servicios de la sociedad de la información (LSSI-CE): el titular de ${p} es ${OWNER}. Correo de contacto: ${email}.`,
        `Los contenidos, el diseño y el código de este sitio son del titular o de sus licenciantes. Las marcas de terceros que se citan para describir formatos de archivo pertenecen a sus dueños.`,
      ],
    },
    en: {
      title: "Legal notice",
      description: "Who owns this site and how to get in touch.",
      body: (p, email) => [
        `Under Spanish Law 34/2002 on information society services (LSSI-CE): ${p} is operated by ${OWNER_EN}. Contact email: ${email}.`,
        `The content, design and code of this site belong to the operator or its licensors. Third-party trademarks mentioned to describe file formats belong to their owners.`,
      ],
    },
  },
};

/** Las páginas legales, en el orden del pie; cada una enlaza a las otras al final. */
export const LEGAL_KEYS = ["privacidad", "terminos", "avisoLegal"] as const;

export type LegalPiece = string | { label: string; href: string; page?: string; hash?: string };
export type LegalBlock = { kind: "h2"; id?: string; text: string } | { kind: "p"; pieces: LegalPiece[] };

const HEADING = /^## (.+?)(?: \{#([a-z0-9-]+)\})?$/;
const LINK = /\[([^\]]+)\]\(([^)\s]+)\)/g;

/** Trocea un párrafo en texto y enlaces; los `@clave#ancla` se quedan sin resolver (la ruta depende del idioma). */
function pieces(text: string): LegalPiece[] {
  const out: LegalPiece[] = [];
  let last = 0;
  for (const m of text.matchAll(LINK)) {
    const [whole, label, target] = m;
    if (m.index > last) out.push(text.slice(last, m.index));
    if (target.startsWith("@")) {
      const [page, hash] = target.slice(1).split("#");
      out.push({ label, href: target, page, hash });
    } else {
      out.push({ label, href: target });
    }
    last = m.index + whole.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

export function parseLegal(blocks: string[]): LegalBlock[] {
  return blocks.map((block) => {
    const h = HEADING.exec(block);
    return h ? { kind: "h2", text: h[1], ...(h[2] ? { id: h[2] } : {}) } : { kind: "p", pieces: pieces(block) };
  });
}
