// Lo que se hace en un formulario antes de que React lo enganche (D-293). Este script va en línea al principio del <body>
// (con el nonce de la CSP) y apunta cada cambio desde el primer momento; lib/early-input.ts lo entrega a React en cuanto
// engancha cada campo. Hace falta apuntarlo antes de React: al hidratar, React 19 devuelve un textarea a su texto inicial.

export const PRE_HYDRATION_KEY = "__antesDeHidratar";

/**
 * Archivos soltados fuera de una zona que los recoja (D-296). El navegador abriría el archivo en la pestaña y se perdería la
 * página con lo que tuviera a medias. Ahora van al campo de archivo que lleve este atributo (el de la herramienta, que solo
 * añade a su lista) como si se hubieran elegido en él, también antes de hidratar; donde no hay ninguno, no se pueden soltar.
 * Las zonas de React siguen mandando: este código va después de ellas y no toca lo que ya hayan atendido.
 * Mientras React hidrata y aún no puede con la zona (le falta su código), detiene el aviso en `document` y no llegaba aquí: el
 * navegador abría el archivo (D-471). Para enterarse hay que escuchar detrás de React, así que se apunta en cada suelta.
 */
export const DROP_ANYWHERE = "data-drop-anywhere";

export type PreHydrationEdits = { edits: Map<EventTarget, string | boolean>; stop: () => void };

export const PRE_HYDRATION_SCRIPT = `(function(){var m=new Map();function r(e){var t=e.target,g=t&&t.tagName;\
if(g!=="INPUT"&&g!=="TEXTAREA"&&g!=="SELECT")return;\
if(Object.keys(t).some(function(k){return k.indexOf("__reactProps")===0}))return;\
var c=t.type==="checkbox"||t.type==="radio";if(t.type==="radio"&&!t.checked)return;m.set(t,c?t.checked:t.value)}\
document.addEventListener("input",r,true);document.addEventListener("change",r,true);\
function f(e){var d=e.dataTransfer;return!e.defaultPrevented&&d&&[].indexOf.call(d.types||[],"Files")>=0&&!(e.target&&e.target.type==="file")}\
function z(){return document.querySelector("input[type=file][${DROP_ANYWHERE}]")}\
window.addEventListener("dragover",function(e){if(!f(e))return;e.preventDefault();if(!z())e.dataTransfer.dropEffect="none"});\
function h(e){if(!f(e))return;e.preventDefault();var i=z(),l=e.dataTransfer.files;\
if(!i||!l.length)return;i.files=l;i.dispatchEvent(new Event("change",{bubbles:true}))}\
window.addEventListener("drop",h);window.addEventListener("drop",function(){\
document.addEventListener("drop",function(e){if(e.cancelBubble)h(e)},{capture:true,once:true})},true);\
window.${PRE_HYDRATION_KEY}={edits:m,stop:function(){document.removeEventListener("input",r,true);\
document.removeEventListener("change",r,true)}}})();`;
