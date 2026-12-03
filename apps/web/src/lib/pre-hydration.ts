// Lo que se hace en un formulario antes de que React lo enganche (D-293). Este script va en línea al principio del <body>
// (con el nonce de la CSP) y apunta cada cambio desde el primer momento; AnimationsReady, al montarse, lo recoge y lo repite
// sobre el campo ya enganchado. Hace falta que sea antes de React: al hidratar, React 19 devuelve un textarea a su texto
// inicial, y el efecto de AnimationsReady puede llegar después.

export const PRE_HYDRATION_KEY = "__antesDeHidratar";

export type PreHydrationEdits = { edits: Map<EventTarget, string | boolean>; stop: () => void };

export const PRE_HYDRATION_SCRIPT = `(function(){var m=new Map();function r(e){var t=e.target,g=t&&t.tagName;\
if(g!=="INPUT"&&g!=="TEXTAREA"&&g!=="SELECT")return;\
if(Object.keys(t).some(function(k){return k.indexOf("__reactProps")===0}))return;\
var c=t.type==="checkbox"||t.type==="radio";if(t.type==="radio"&&!t.checked)return;m.set(t,c?t.checked:t.value)}\
document.addEventListener("input",r,true);document.addEventListener("change",r,true);\
window.${PRE_HYDRATION_KEY}={edits:m,stop:function(){document.removeEventListener("input",r,true);\
document.removeEventListener("change",r,true)}}})();`;
