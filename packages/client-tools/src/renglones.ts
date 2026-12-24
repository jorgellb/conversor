// Partir un texto en letras completas y en renglones como lo hace el navegador en pantalla (D-412). Sin dependencias: lo usan
// el editor y el worker.

/** Hebreo, árabe y demás escrituras de derecha a izquierda. */
export const RTL = /[\u0590-\u08FF\uFB1D-\uFDFF\uFE70-\uFEFE\u{10800}-\u{10FFF}\u{1E800}-\u{1EFFF}]/u;

/** Si un renglón se escribe de derecha a izquierda: lo dice su primera letra, como `dir="auto"` en una página. */
export const rightToLeft = (text: string) => RTL.test(/\p{L}/u.exec(text)?.[0] ?? "");

const segmenter =
  typeof Intl !== "undefined" && "Segmenter" in Intl
    ? new Intl.Segmenter(undefined, { granularity: "grapheme" })
    : null;

/** Letras como las ve una persona: una familia de emojis, una bandera o una vocal con dos acentos son una sola. */
export function graphemes(text: string): string[] {
  if (!segmenter || !/[^\u0000-\u02FF]/.test(text)) return Array.from(text);
  return Array.from(segmenter.segment(text), (s) => s.segment);
}

// Chino, japonés y coreano se parten entre letra y letra, y los emojis también; nunca antes de un cierre ni tras una apertura.
const IDEOGRAPH =
  /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Hangul}\u3000-\u303F\uFF00-\uFFEF]|\p{Extended_Pictographic}/u;
/** Escritura sin espacios, que cambia de renglón entre dos letras cualesquiera. */
export const breaksAnywhere = (text: string) => IDEOGRAPH.test(text);

const CLOSING = /^[\p{Pe}\p{Pf}、。，．！？：；…ー々ぁぃぅぇぉっゃゅょァィゥェォッャュョ!?.,:;%]/u;
const OPENING = /[\p{Ps}\p{Pi}]$/u;

/** Trozos de una palabra entre los que se puede cambiar de renglón. */
function pieces(word: string): string[] {
  const hyphens = word.split(/(?<=[\p{L}\d]-)(?=\p{L})/u);
  if (!IDEOGRAPH.test(word)) return hyphens;
  const out: string[] = [];
  let last = "";
  for (const letter of graphemes(word)) {
    const joined =
      !last || CLOSING.test(letter) || OPENING.test(last) || (!IDEOGRAPH.test(letter) && !IDEOGRAPH.test(last));
    if (joined && out.length) out[out.length - 1] += letter;
    else out.push(letter);
    last = letter;
  }
  return out;
}

/** Renglones que caben en `max`; una palabra que sola no cabe (una dirección web) se parte por donde toque. */
export function wrapLines(text: string, widthOf: (s: string) => number, max: number): string[] {
  const lines: string[] = [];
  for (const paragraph of text.split(/\r\n?|\n/)) {
    let line = "";
    for (const word of paragraph.split(/(\s+)/).flatMap(pieces)) {
      if (!word) continue;
      if (widthOf((line + word).trimEnd()) <= max) {
        line += word;
        continue;
      }
      if (line.trim()) lines.push(line.trimEnd());
      line = word.trimStart();
      if (widthOf(line) <= max) continue;
      let rest = graphemes(line);
      while (rest.length > 1 && widthOf(rest.join("")) > max) {
        let [low, high] = [1, rest.length - 1];
        while (low < high) {
          const middle = Math.ceil((low + high) / 2);
          if (widthOf(rest.slice(0, middle).join("")) <= max) low = middle;
          else high = middle - 1;
        }
        lines.push(rest.slice(0, low).join(""));
        rest = rest.slice(low);
      }
      line = rest.join("");
    }
    lines.push(line.trimEnd());
  }
  return lines;
}
