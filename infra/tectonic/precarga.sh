#!/bin/sh
# Llena la caché de Tectonic con los documentos de precarga (F6-K, D-227, D-230). Uso: precarga.sh <tectonic> <caché>.
# Clases (article, report, book, KOMA, memoir, letter, beamer), paquetes habituales de tesis y apuntes y los estilos de
# BibTeX más usados: cada estilo necesita una compilación con su \bibliographystyle para que Tectonic descargue su .bst.
# En documentos.sh, lo demás que llevan los documentos de verdad: tamaños y letras, un centenar largo de paquetes, clases de
# revistas y currículos, temas de Beamer e idiomas. Unos 75 MB más de caché.
set -eu
exe="$1"; cache="$2"; here="$(cd "$(dirname "$0")" && pwd)"
export TECTONIC_CACHE_DIR="$cache"

# Tectonic baja de la red lo que no tiene en la caché: un corte tumbaba la imagen (D-320). Se reintenta hasta 4 veces con
# espera creciente, y cada intento sigue con lo que ya está en la caché.
retry() {
  n=1
  until "$@"; do
    if [ "$n" -ge 4 ]; then return 1; fi
    echo "precarga: falló «$*» (intento $n); se reintenta en $((n * 10)) s" >&2
    sleep $((n * 10))
    n=$((n + 1))
  done
}
tmp="$(mktemp -d)"
cp "$here/precarga.tex" "$here/precarga-beamer.tex" "$tmp/"
cat > "$tmp/refs.bib" <<'BIB'
@article{knuth84, author = {Donald E. Knuth}, title = {Literate Programming}, journal = {The Computer Journal}, year = {1984}, volume = {27}, pages = {97--111}}
@book{lamport94, author = {Leslie Lamport}, title = {{\LaTeX}: A Document Preparation System}, publisher = {Addison-Wesley}, year = {1994}}
BIB
for cls in report book scrartcl scrreprt scrbook memoir; do
  cat > "$tmp/c-$cls.tex" <<TEX
\\documentclass{$cls}
\\usepackage[spanish]{babel}
\\usepackage{lmodern,cleveref,makeidx,multicol,wrapfig,appendix,ragged2e,algorithm,algpseudocode,pdfpages,xurl,tocbibind}
\\makeindex
\\begin{document}
\\tableofcontents
\\chapter{Uno}\\label{c}Ver \\cref{c}.
\\end{document}
TEX
done
sed -i 's/\\chapter{Uno}/\\section{Uno}/' "$tmp/c-scrartcl.tex"
printf '\\documentclass{letter}\\begin{document}\\begin{letter}{A}\\opening{Hola}x\\closing{Adiós}\\end{letter}\\end{document}\n' > "$tmp/c-letter.tex"
for st in plain alpha abbrv unsrt ieeetr apalike siam acm plainnat unsrtnat abbrvnat; do
  case "$st" in *nat) pkg='\usepackage{natbib}' ;; *) pkg='' ;; esac
  printf '\\documentclass{article}%s\\begin{document}Texto \\cite{knuth84}.\\nocite{*}\\bibliographystyle{%s}\\bibliography{refs}\\end{document}\n' "$pkg" "$st" > "$tmp/b-$st.tex"
done
cd "$tmp"
. "$here/documentos.sh"
retry "$exe" -X compile precarga.tex >/dev/null  # el primero, solo: crea el formato de LaTeX
# Los demás, de cuatro en cuatro: casi todo el tiempo es esperar a la red, archivo a archivo. Tectonic baja cada uno a un
# nombre propio del proceso y luego lo renombra, así que varios a la vez no estropean la caché.
quarter() {
  i=0
  for f in precarga-beamer.tex [bcfiklpxy]-*.tex; do
    i=$((i + 1))
    [ $((i % 4)) -eq "$1" ] || continue
    retry "$exe" -X compile "$f" >/dev/null 2>"$f.err" || { cat "$f.err" >&2; return 1; }
  done
}
pids=''
for k in 0 1 2 3; do quarter "$k" & pids="$pids $!"; done
for pid in $pids; do wait "$pid"; done
printf '\\documentclass{article}\\usepackage[backend=bibtex]{biblatex}\\addbibresource{refs.bib}\\begin{document}Texto \\cite{knuth84}.\\printbibliography\\end{document}\n' > biblatex.tex
retry "$exe" -X compile biblatex.tex >/dev/null
# Tectonic apunta en hashes/*.lock cuándo comprobó el paquete y a los 7 días vuelve a preguntar a la red, también con
# --only-cached. El trabajador no tiene red ni puede leer los certificados del sistema (Landlock), así que Tectonic se cae:
# latex-a-pdf dejaba de funcionar una semana después de construir la imagen (D-358). La versión del paquete va fija en el
# binario, así que no hay nada que volver a comprobar: la fecha se pone en 2100.
locks=0
for lock in "$cache"/bundles/hashes/*.lock; do
  [ -f "$lock" ] || continue
  printf 4102444800 > "$lock"
  locks=$((locks + 1))
done
[ "$locks" -gt 0 ] || { echo "precarga: no hay bundles/hashes/*.lock; mira si esta versión de Tectonic guarda la fecha en otro sitio" >&2; exit 1; }
# Comprobación: con --only-cached, el informe y la bibliografía compilan sin red y sin citas sin resolver.
"$exe" -X compile --only-cached c-report.tex >/dev/null
"$exe" -X compile --only-cached --keep-intermediates b-plain.tex >/dev/null
grep -q "Knuth" b-plain.bbl
cd /
rm -r "$tmp"
