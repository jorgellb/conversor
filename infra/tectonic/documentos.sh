# Documentos de precarga con lo que llevan los .tex de verdad (se lee desde precarga.sh, dentro de su carpeta temporal).
# Con solo «[12pt]{article}» o «[T1]{fontenc}» no compilaba casi nada: Tectonic guarda archivo a archivo, y cada tamaño,
# cada letra y cada paquete que no se ha usado aquí falta después, porque el trabajador no tiene red.

# doc <nombre> <[opciones]{clase}> <preámbulo> <cuerpo>
doc() { printf '\\documentclass%s\n%s\n\\begin{document}\n%s\n\\end{document}\n' "$2" "$3" "$4" > "$1.tex"; }

# Todos los tamaños de letra con sus formas, y las fórmulas en cada uno.
cat > muestra.tex <<'TEX'
\def\ambos{\csname mathbb\endcsname{R}\csname mathfrak\endcsname{g}}
\def\formas{{\upshape Aa1ñ}{\itshape Aa1}{\slshape Aa1}{\scshape Aa1}{\bfseries Aa1{\itshape Aa1}{\slshape Aa1}{\scshape Aa1}}}
\def\cuerpo{{\rmfamily\formas}{\sffamily\formas}{\ttfamily\formas}\textbullet\ \texteuro\ «a» ``b'' $a_{1_2}^{b^c}\sum\alpha\mathbf{x}\mathcal{L}\left(\frac12\right)\leq\infty+\sin x\mathrm{a}\mathit{a}\mathsf{a}\mathtt{a}\ambos$ {\boldmath$a_{1_2}^{b^c}\sum\alpha\leq$}\par}
{\tiny\cuerpo}{\scriptsize\cuerpo}{\footnotesize\cuerpo}{\small\cuerpo}{\normalsize\cuerpo}{\large\cuerpo}
{\Large\cuerpo}{\LARGE\cuerpo}{\huge\cuerpo}{\Huge\cuerpo}
TEX
m='\input{muestra}'
t1='\usepackage[utf8]{inputenc}\usepackage[T1]{fontenc}\usepackage{textcomp}'
ams='\usepackage{amsmath,amssymb,amsfonts,amsthm}'

for pt in 10 11 12; do
  for cls in article report book; do doc "l-$cls-$pt" "[${pt}pt,a4paper,twoside]{$cls}" "$ams" "$m\\footnote{x}"; done
  doc "l-t1-$pt" "[${pt}pt]{article}" "$t1$ams" "$m"
  doc "l-ot1-$pt" "[${pt}pt]{article}" "\\usepackage[OT1]{fontenc}$ams" "$m"
  doc "l-lm-$pt" "[${pt}pt]{article}" "$t1\\usepackage{lmodern}$ams" "$m"
  doc "l-koma-$pt" "[fontsize=${pt}pt]{scrartcl}" "$t1$ams" "$m"
  doc "l-memoir-$pt" "[${pt}pt]{memoir}" "$t1$ams" "$m"
done
for pt in 14 17; do doc "l-ext-$pt" "[${pt}pt]{extarticle}" "$t1$ams" "$m"; done
for cls in extreport extbook; do doc "l-$cls" "[14pt]{$cls}" "$t1$ams" "$m"; done
for f in times helvet courier mathptmx mathpazo palatino newtxtext,newtxmath newpxtext,newpxmath charter libertine tgtermes tgheros \
         tgpagella bookman avant fourier kpfonts cmbright inconsolata txfonts pxfonts sourcesanspro roboto opensans lato; do
  doc "f-$f" "[12pt]{article}" "$ams\\usepackage{$f}" "$m"
done
# Los equivalentes OpenType que latex-a-pdf pone a times, helvet, mathpazo… (tools/utils/latex_xetex.py).
otf=''
for f in termes heros cursor pagella bonum adventor schola; do for s in regular italic bold bolditalic; do otf="$otf texgyre$f-$s"; done; done
for s in Roman Italic Bold BoldItalic; do otf="$otf XCharter-$s"; done
for s in Regular Italic Bold BoldItalic; do otf="$otf Erewhon-$s"; done
for s in rm ti bx bi ss si sx so tt it tb tx; do otf="$otf cmun$s"; done
doc f-otf "{article}" "" "$(for f in $otf; do printf '{\\font\\x="[%s.otf]"\\x A}\n' "$f"; done)"
# Las letras Type 1 de las fórmulas y los símbolos, en todos sus tamaños: falta una y el PDF no sale.
# Una familia por documento: con más de cien letras a la vez, el paso a PDF de Tectonic se cae.
for f in cmr:5:6:7:8:9:10:12:17 cmmi:5:6:7:8:9:10:12 cmsy:5:6:7:8:9:10 cmex:7:8:9:10 cmbx:5:6:7:8:9:10:12 cmti:7:8:9:10:12 cmss:8:9:10:12:17 \
         cmsl:8:9:10:12 cmtt:8:9:10:12 cmcsc:8:9:10 cmmib:5:6:7:8:9:10 cmbsy:5:6:7:8:9:10 cmssbx:10 cmssi:8:9:10:12:17 cmbxti:10 cmsltt:10 \
         msam:5:6:7:8:9:10 msbm:5:6:7:8:9:10 eufm:5:6:7:8:9:10 eufb:5:6:7:8:9:10 eurm:5:6:7:8:9:10 eusm:5:6:7:8:9:10 rsfs:5:7:10 \
         lasy:5:6:7:8:9:10 wasy:5:6:7:8:9:10 stmary:5:6:7:8:9:10 dsrom:8:10:12 line:10 lcircle:10; do
  doc "f-ps-${f%%:*}" "{article}" "" "$(for size in $(echo "${f#*:}" | tr ':' ' '); do printf '{\\font\\x=%s \\x A\\char0 }\n' "${f%%:*}$size"; done)"
done
doc f-arial "[12pt]{article}" "\\usepackage[scaled=.92]{helvet}\\renewcommand{\\familydefault}{\\sfdefault}\\usepackage{sectsty,sansmath}" "\\section{A}$m"

# Paquetes que se llevan bien entre sí, por temas.
doc p-math "{article}" "$t1$ams"'\usepackage{mathtools,bm,cancel,physics,mathrsfs,dsfont,stmaryrd,esint,nicefrac,xfrac,units,cases,empheq,thmtools,thm-restate,eucal,upgreek,gensymb,wasysym,marvosym,pifont,eurosym,relsize,accents,mathdots}' \
  '$\bm{x}\cancel{y}\mathscr{L}\mathds{1}\llbracket a\rrbracket\oiint\sfrac12\upalpha\degree$ \euro\ \EUR{} \ding{51}\ding{55}\smiley'
doc p-ciencia "{article}" "$t1"'\usepackage[version=4]{mhchem}\usepackage{chemfig,siunitx,circuitikz,tikz-cd,forest,pgfgantt,pgf-pie,tikz-qtree,braket}' \
  '\ce{H2O + CO2 -> H2CO3} \chemfig{A-B=C} \qty{3}{\meter\per\second} \begin{circuitikz}\draw (0,0) to[R=$R$] (2,0) to[battery1] (2,2);\end{circuitikz}
\begin{tikzcd}A\arrow[r,"f"]&B\end{tikzcd}\begin{forest}[A[B][C]]\end{forest}\begin{ganttchart}{1}{4}\ganttbar{a}{1}{2}\end{ganttchart}\begin{tikzpicture}\pie{40/a,60/b}\end{tikzpicture}'
doc p-tikz "{article}" '\usepackage{tikz,pgfplots,pgfplotstable}\pgfplotsset{compat=1.18}\usetikzlibrary{arrows,arrows.meta,automata,backgrounds,calc,chains,decorations.pathmorphing,decorations.pathreplacing,decorations.markings,decorations.text,fit,graphs,intersections,matrix,mindmap,patterns,patterns.meta,petri,positioning,quotes,angles,shadows,shapes,shapes.geometric,shapes.misc,shapes.multipart,shapes.symbols,shapes.arrows,shapes.callouts,spy,through,topaths,trees,fadings,babel,external,bending,er,3d,perspective,calendar,scopes,plotmarks,shadings,turtle,svg.path}\usepgfplotslibrary{fillbetween,groupplots,polar,statistics,dateplot,colormaps,colorbrewer,units}' \
  '\begin{tikzpicture}\node[draw,drop shadow,fill=red] {a};\end{tikzpicture}\begin{tikzpicture}\begin{axis}[ybar,colormap/viridis]\addplot coordinates {(1,2)(2,3)};\end{axis}\end{tikzpicture}\begin{tikzpicture}\begin{axis}\addplot3[surf] {x*y};\end{axis}\end{tikzpicture}'
doc p-tablas "{article}" "$t1"'\usepackage[table,dvipsnames,svgnames,x11names]{xcolor}\usepackage{colortbl,makecell,multirow,threeparttable,threeparttablex,longtable,ltablex,xltabular,tabulary,dcolumn,hhline,diagbox,supertabular,arydshln,booktabs,rotating,pdflscape,lscape,adjustbox,csvsimple,bigstrut,bigdelim}' \
  '\begin{tabular}{|c|c|}\hline\rowcolor{gray!20}\makecell{a\\b}&\diagbox{a}{b}\\\hline\end{tabular}\begin{sidewaystable}x\end{sidewaystable}'
doc p-tblr "{article}" '\usepackage{tabularray}\UseTblrLibrary{booktabs,siunitx,amsmath,diagbox}' '\begin{tblr}{hlines}a&b\\\end{tblr}'
doc p-cajas "{article}" "$t1"'\usepackage[most]{tcolorbox}\tcbuselibrary{listings,theorems,documentation}\usepackage{mdframed,framed,fancybox,soul,soulutf8,todonotes,cancel}\usepackage[normalem]{ulem}\newmdenv[linecolor=red]{caja}' \
  '\begin{tcolorbox}[title=a,breakable,enhanced,drop shadow]x\end{tcolorbox}\begin{caja}x\end{caja}\begin{framed}x\end{framed}\begin{shaded*}x\end{shaded*}\hl{a}\ul{b}\uline{c}\sout{d}\todo{x}\shadowbox{a}' 
sed -i 's/\\begin{document}/\\definecolor{shadecolor}{gray}{.9}\\begin{document}/' p-cajas.tex
doc p-tcolorbox "{article}" '\usepackage{tcolorbox}\tcbuselibrary{skins,breakable,xparse}' '\begin{tcolorbox}x\end{tcolorbox}'
doc p-texto "[12pt,a4paper]{report}" "$t1"'\usepackage[spanish,es-tabla,es-noshorthands]{babel}\usepackage{sidenotes,blindtext,lettrine,epigraph,lastpage,changepage,titling,titletoc,tocloft,bookmark,comment,enumerate,paralist,textpos,placeins,afterpage,chngcntr,xspace,xparse,xstring,ifthen,calc,etoolbox,xkeyval,emptypage,indentfirst,needspace,hyphenat,moresize,anyfontsize,lineno,background,eso-pic,everypage,wallpaper,pdfpages,qrcode,datetime2,balance,marginnote,footmisc,footnote,tablefootnote,fnpct,alltt,moreverb,verbatimbox,fancyvrb,epsfig,graphbox,overpic,wrapfig,floatrow,import,subfiles,standalone,docmute,catchfile,currfile,truncate,varwidth,pbox,array,tasks,multicol,parcolumns,paracol,relsize,letterspace}\usepackage[acronym,toc,nonumberlist]{glossaries}\makeglossaries\newacronym{a}{A}{Aa}' \
  '\tableofcontents\chapter{A}\lettrine{H}{ola} \gls{a} \pageref{LastPage}
\begin{Verbatim}[frame=single]
x
\end{Verbatim}
\qrcode{hola}\marginnote{x}\blindtext'
doc p-capitulos "[12pt]{book}" "$t1"'\usepackage[Lenny]{fncychap}\usepackage[spanish]{babel}\usepackage{quotchap,minitoc,nomencl,imakeidx,acronym,subfigure,datetime,fancyheadings}' '\chapter{A}\begin{acronym}\acro{a}[A]{Aa}\end{acronym}'
doc p-pagina "[letterpaper,11pt]{article}" '\usepackage{latexsym}\usepackage[empty]{fullpage}\usepackage[usenames,dvipsnames]{color}\usepackage{a4wide,anysize,vmargin,subfig,cite,doi,orcidlink,authblk,abstract,multibib,varioref,nameref,stfloats,flushend,cuted,epic,eepic,newfloat,endnotes,ccicons,menukeys,numprint,outlines,mdwlist,ctable,tabu,warpcol,hologo,metalogo,dirtytalk,textgreek,shapepar,contour,accsupp,scalerel,stackengine,fp,ifoddpage,zref,totpages,totcount,fix-cm,gincltex,etaremune,regexpatch,environ,soul,xurl,titleps,extramarks}\usepackage{fontspec}' \
  '\begin{figure}\subfloat[a]{x}\end{figure}\ccby\hologo{LaTeX}'
doc p-math2 "{article}" "$ams"'\usepackage{amscd,tensor,slashed,yfonts,calrsfs,bussproofs,bytefield,karnaugh-map,minibox,boxedminipage,nccmath,arcs,yhmath,polynom,systeme,spalign,gauss,blkarray,easybmat,commath,derivative,xy,nicematrix,interval,chemformula,mathastext,tkz-euclide,tkz-tab,tikzpagenodes}\xyoption{all}' \
  '$\slashed{D}\widetriangle{ABC}$ \xymatrix{A\ar[r]&B}\begin{bytefield}{8}\bitbox{8}{a}\end{bytefield}'
doc p-algoritmos "{article}" "$t1"'\usepackage[ruled,vlined,linesnumbered,spanish]{algorithm2e}\usepackage{listings,listingsutf8,color,pythonhighlight,matlab-prettifier}' \
  '\begin{algorithm}\KwData{x}\If{a}{b}\caption{c}\end{algorithm}\begin{lstlisting}[language=Python]
x=1
\end{lstlisting}\begin{lstlisting}[language=Java]
x
\end{lstlisting}'
doc p-algorithmic "{article}" '\usepackage{algorithm,algorithmic}' '\begin{algorithm}\begin{algorithmic}\STATE x\end{algorithmic}\end{algorithm}'
doc p-koma "{scrartcl}" '\usepackage{scrlayer-scrpage,scrhack,listings}\ohead{a}' 'x'
doc p-graficos "{article}" '\usepackage{epstopdf,svg,media9,animate}' 'x'
doc p-iconos "{article}" '\usepackage{fontawesome5,fontawesome,academicons}' '\faGithub\faEnvelope\faIcon{phone}\faLinkedin\faHome'
doc p-poly "{article}" '\usepackage{polyglossia}\setdefaultlanguage{spanish}\setotherlanguages{english,french,german,italian,portuguese,catalan}\usepackage{unicode-math}' 'Hola $x^2$'
doc i-russian "{article}" '\usepackage[english,russian]{babel}\usepackage{fontspec}\setmainfont{cmunrm.otf}' 'Привет \today'
doc i-greek "{article}" '\usepackage[english,greek]{babel}\usepackage{fontspec}\setmainfont{cmunrm.otf}' 'x \today'
for l in polish romanian turkish swedish ukrainian; do doc "i-$l" "{article}" "\\usepackage[$l]{babel}\\usepackage{fontspec}\\setmainfont{cmunrm.otf}" 'x \today'; done
for l in catalan galician basque portuguese french italian ngerman dutch latin; do doc "i-$l" "{article}" "$t1\\usepackage[$l]{babel}" 'x \today'; done
for l in american british mexico; do doc "i-$l" "{article}" "$t1\\usepackage[$l]{babel}" 'x \today'; done
sed -i 's/\[mexico\]/[spanish,mexico]/' i-mexico.tex
doc p-apacite "{article}" '\usepackage{apacite}' 'Texto \cite{knuth84}.\bibliographystyle{apacite}\bibliography{refs}'

# Clases de revistas, trabajos, exámenes, currículos y carteles.
for o in conference journal; do doc "k-ieee-$o" "[$o]{IEEEtran}" "$ams\\usepackage{cite,graphicx,textcomp,xcolor}" "\\title{A}\\author{\\IEEEauthorblockN{A}}\\maketitle $m\\cite{knuth84}\\bibliographystyle{IEEEtran}\\bibliography{refs}"; done
doc k-elsarticle "[preprint,12pt]{elsarticle}" "$ams\\usepackage{lineno}" "\\begin{frontmatter}\\title{A}\\author{A}\\begin{abstract}x\\end{abstract}\\end{frontmatter}\\cite{knuth84}\\bibliographystyle{elsarticle-num}\\bibliography{refs}"
doc k-elsharv "[review,authoryear]{elsarticle}" "$ams" "\\cite{knuth84}\\bibliographystyle{elsarticle-harv}\\bibliography{refs}"
doc k-llncs "[runningheads]{llncs}" "$t1" "\\title{A}\\author{A}\\institute{B}\\maketitle\\cite{knuth84}\\bibliographystyle{splncs04}\\bibliography{refs}"
doc k-revtex "[aps,prl,twocolumn]{revtex4-2}" "$ams\\usepackage{dcolumn,bm}" "\\title{A}\\author{A}\\affiliation{B}\\begin{abstract}x\\end{abstract}\\maketitle\\cite{knuth84}\\bibliography{refs}"
doc k-acm "[sigconf,nonacm]{acmart}" "" "\\title{A}\\author{A}\\affiliation{\\institution{B}\\country{C}}\\begin{abstract}x\\end{abstract}\\maketitle\\section{A}x\\cite{knuth84}\\bibliographystyle{ACM-Reference-Format}\\bibliography{refs}"
doc k-amsart "[12pt]{amsart}" "$ams" "\\title{A}\\author{A}\\maketitle $m"
doc k-exam "[12pt,addpoints]{exam}" "$t1" "\\begin{questions}\\question[2] A\\begin{choices}\\choice a\\end{choices}\\end{questions}\\gradetable"
doc k-standalone "[border=2pt,tikz]{standalone}" "" "\\begin{tikzpicture}\\draw (0,0)--(1,1);\\end{tikzpicture}"
doc k-cv "[11pt,a4paper,sans]{moderncv}" "$t1\\moderncvstyle{classic}\\moderncvcolor{blue}\\name{A}{B}\\email{a@b.c}\\phone[mobile]{1}\\social[github]{x}\\social[linkedin]{x}\\homepage{x}\\address{a}{b}{c}\\title{x}" "\\makecvtitle\\section{A}\\cventry{1}{a}{b}{c}{d}{e}\\cvitem{a}{b}"
for s in casual banking oldstyle fancy; do doc "k-cv-$s" "[11pt,a4paper,sans]{moderncv}" "$t1\\moderncvstyle{$s}\\moderncvcolor{green}\\name{A}{B}\\email{a@b.c}\\phone[mobile]{1}" "\\makecvtitle\\section{A}\\cventry{1}{a}{b}{c}{d}{e}"; done
doc k-tufte "{tufte-handout}" "" "\\section{A}x\\sidenote{a}"
doc k-a0 "[portrait,a0paper]{a0poster}" "$t1\\usepackage{multicol}" "x"
doc k-tikzposter "[a0paper]{tikzposter}" "\\title{A}\\author{B}\\institute{C}" "\\maketitle\\block{A}{x}"
doc k-minimal "{minimal}" "" "x"
doc k-proc "{proc}" "" "x"
doc k-slides "{slides}" "" "\\begin{slide}x\\end{slide}"
doc k-apa7 "[man,floatsintext]{apa7}" "\\usepackage[american]{babel}\\usepackage{csquotes}\\title{A}\\shorttitle{A}\\author{B}\\affiliation{C}\\abstract{x}" "\\maketitle x"

# Presentaciones: todos los temas de Beamer, uno detrás de otro (basta con cargarlos: el choque de opciones no importa), y Metropolis.
temas=''
for th in AnnArbor Antibes Bergen Berkeley Berlin Boadilla CambridgeUS Copenhagen Darmstadt Dresden EastLansing Frankfurt Goettingen Hannover \
          Ilmenau JuanLesPins Luebeck Madrid Malmoe Marburg Montpellier PaloAlto Pittsburgh Rochester Singapore Szeged Warsaw default; do
  temas="$temas\\usetheme{$th}"
done
for co in albatross beaver beetle crane dolphin dove fly lily orchid rose seagull seahorse spruce whale wolverine sidebartab default; do
  temas="$temas\\usecolortheme{$co}"
done
for part in circles rectangles rounded inmargin; do temas="$temas\\useinnertheme{$part}"; done
for part in infolines miniframes shadow sidebar smoothbars smoothtree split tree; do temas="$temas\\useoutertheme{$part}"; done
diapo='\begin{frame}\titlepage\end{frame}\section{S}\begin{frame}{T}\begin{itemize}\item<1-> a\end{itemize}\begin{block}{b}$x^2$\end{block}\end{frame}'
doc b-temas "[aspectratio=169]{beamer}" "$t1\\makeatletter\\def\\@latex@error#1#2{}\\makeatother$temas\\title{A}\\author{B}" "$diapo"
doc b-metropolis "{beamer}" "\\usetheme{metropolis}\\title{A}\\author{B}" "$diapo"
for pt in 10 12; do doc "b-$pt" "[${pt}pt]{beamer}" "$t1\\usetheme{Madrid}\\title{A}\\author{B}" "$diapo"; done
doc b-fuentes "[11pt]{beamer}" '\usefonttheme{professionalfonts}\usefonttheme{serif}\usefonttheme{structurebold}\useoutertheme{infolines}\useinnertheme{rounded}\usepackage{appendixnumberbeamer}\setbeamercovered{transparent}' "\\begin{frame}{T}$m\\end{frame}"

# Bibliografías: BibLaTeX con BibTeX y los estilos de siempre.
for st in numeric-comp authoryear alphabetic ieee verbose authortitle; do
  doc "x-$st" "{article}" "\\usepackage[spanish]{babel}\\usepackage{csquotes}\\usepackage[backend=bibtex,style=$st]{biblatex}\\addbibresource{refs.bib}" 'Texto \cite{knuth84}.\printbibliography'
done
for st in agsm dcu IEEEtranN chicago aer achemso naturemag vancouver; do
  doc "y-$st" "{article}" '\usepackage[numbers]{natbib}' "Texto \\citep{knuth84}.\\bibliographystyle{$st}\\bibliography{refs}"
done
