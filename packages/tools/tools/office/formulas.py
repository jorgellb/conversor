"""Fórmulas de LaTeX a MathML, que Chromium dibuja solo: las de un Markdown de GitHub, Obsidian, Notion o un chat de IA.

Entiende lo que se escribe en apuntes y documentación: fracciones, raíces, índices, letras griegas, sumatorios, matrices,
sistemas, acentos y alineaciones. Lo que no conoce lanza `Unknown` y quien llama enseña la fórmula tal como está escrita:
mejor el código a la vista que una fórmula a medias.
"""
from __future__ import annotations

import html
import re

MAX_DEPTH = 40
MAX_LENGTH = 20_000
NBSP = "\u00a0"


class Unknown(ValueError):
    """Una orden de LaTeX que no está aquí, o una fórmula mal cerrada."""


def _table(text: str) -> dict[str, str]:
    words = text.split()
    return dict(zip(words[::2], words[1::2], strict=True))


LETTERS = _table("""alpha α beta β gamma γ delta δ epsilon ϵ varepsilon ε zeta ζ eta η theta θ vartheta ϑ iota ι kappa κ lambda λ mu μ nu ν
xi ξ omicron ο pi π varpi ϖ rho ρ varrho ϱ sigma σ varsigma ς tau τ upsilon υ phi ϕ varphi φ chi χ psi ψ omega ω Gamma Γ Delta Δ
Theta Θ Lambda Λ Xi Ξ Pi Π Sigma Σ Upsilon Υ Phi Φ Psi Ψ Omega Ω infty ∞ partial ∂ nabla ∇ ell ℓ hbar ℏ Re ℜ Im ℑ aleph ℵ wp ℘
emptyset ∅ varnothing ∅ imath ı jmath ȷ top ⊤ bot ⊥ angle ∠ triangle △ square □ blacksquare ■ Box □ degree ° prime ′ R ℝ N ℕ Z ℤ Q ℚ
C ℂ dag † ddag ‡ S § P ¶ pounds £ euro € checkmark ✓ star ⋆ bigstar ★ clubsuit ♣ diamondsuit ♢ heartsuit ♡ spadesuit ♠""")
OPERATORS = _table("""cdot ⋅ times × div ÷ pm ± mp ∓ ast ∗ circ ∘ bullet ∙ oplus ⊕ ominus ⊖ otimes ⊗ odot ⊙ wedge ∧ land ∧ vee ∨ lor ∨ cap ∩ cup ∪
setminus ∖ neg ¬ lnot ¬ forall ∀ exists ∃ nexists ∄ in ∈ notin ∉ ni ∋ subset ⊂ supset ⊃ subseteq ⊆ supseteq ⊇ subsetneq ⊊ supsetneq ⊋
le ≤ leq ≤ leqslant ⩽ ge ≥ geq ≥ geqslant ⩾ ne ≠ neq ≠ ll ≪ gg ≫ approx ≈ sim ∼ simeq ≃ cong ≅ equiv ≡ propto ∝ mid ∣ nmid ∤ parallel ∥
perp ⟂ models ⊨ vdash ⊢ dashv ⊣ prec ≺ succ ≻ preceq ⪯ succeq ⪰ doteq ≐ triangleq ≜ coloneqq ≔ to → rightarrow → leftarrow ← gets ←
leftrightarrow ↔ Rightarrow ⇒ Leftarrow ⇐ Leftrightarrow ⇔ implies ⟹ impliedby ⟸ iff ⟺ mapsto ↦ longmapsto ⟼ longrightarrow ⟶
longleftarrow ⟵ Longrightarrow ⟹ Longleftarrow ⟸ Longleftrightarrow ⟺ longleftrightarrow ⟷ uparrow ↑ downarrow ↓ updownarrow ↕
Uparrow ⇑ Downarrow ⇓ hookrightarrow ↪ rightharpoonup ⇀ rightleftharpoons ⇌ leftharpoonup ↼ nearrow ↗ searrow ↘ swarrow ↙ nwarrow ↖
ldots … dots … dotsc … dotso … cdots ⋯ dotsb ⋯ vdots ⋮ ddots ⋱ therefore ∴ because ∵ colon : lt < gt > vert | Vert ‖ lvert | rvert |
lVert ‖ rVert ‖ langle ⟨ rangle ⟩ lfloor ⌊ rfloor ⌋ lceil ⌈ rceil ⌉ lbrace { rbrace } lbrack [ rbrack ] backslash ∖ | ‖ { { } } % % # # & & $ $ _ _""")
BIG = _table("""sum ∑ prod ∏ coprod ∐ int ∫ iint ∬ iiint ∭ oint ∮ bigcup ⋃ bigcap ⋂ bigoplus ⨁ bigotimes ⨂ bigvee ⋁ bigwedge ⋀ bigsqcup ⨆ biguplus ⨄""")
INTEGRALS = set("∫∬∭∮")
FUNCTIONS = set("""sin cos tan cot sec csc arcsin arccos arctan sinh cosh tanh coth log ln lg exp det dim ker deg arg hom gcd max min sup inf lim
liminf limsup Pr sen tg cotg arcsen arctg sgn rang""".split())
UNDER = {"max", "min", "sup", "inf", "lim", "liminf", "limsup", "det", "gcd", "Pr"}
ACCENTS = {"hat": "^", "widehat": "^", "tilde": "~", "widetilde": "~", "bar": "¯", "vec": "→", "overrightarrow": "→",
           "overleftarrow": "←", "dot": "˙", "ddot": "¨", "dddot": "⃛", "check": "ˇ", "breve": "˘", "acute": "´", "grave": "`",
           "mathring": "˚", "overbrace": "⏞", "underbrace": "⏟"}
STRETCHY = {"widehat", "widetilde", "overrightarrow", "overleftarrow", "overbrace", "underbrace"}
RULES = {"overline": "border-top:.06em solid;padding-top:.12em", "underline": "border-bottom:.06em solid;padding-bottom:.12em"}
SPACES = {",": 0.17, "thinspace": 0.17, ":": 0.22, ">": 0.22, "medspace": 0.22, ";": 0.28, "thickspace": 0.28, "!": -0.17, "negthinspace": -0.17,
          " ": 0.33, "\n": 0.33, "quad": 1, "qquad": 2, "enspace": 0.5}
IGNORED = set("displaystyle textstyle scriptstyle scriptscriptstyle limits nolimits nonumber notag noindent centering allowbreak hfill".split())
TEXT = {"text", "textrm", "textnormal", "textup", "mbox", "hbox", "textbf", "textit", "textsf", "texttt", "emph"}
SIZES = {f"{size}{side}": em for size, em in (("big", 1.2), ("Big", 1.8), ("bigg", 2.4), ("Bigg", 3)) for side in ("", "l", "r", "m")}
FENCES = {"matrix": ("", ""), "smallmatrix": ("", ""), "pmatrix": ("(", ")"), "bmatrix": ("[", "]"), "Bmatrix": ("{", "}"), "vmatrix": ("|", "|"),
          "Vmatrix": ("‖", "‖"), "cases": ("{", ""), "dcases": ("{", ""), "rcases": ("", "}"), "array": ("", "")}
ALIGNED = {"aligned", "align", "align*", "alignat", "alignat*", "alignedat", "split", "eqnarray", "eqnarray*"}
GATHERED = {"gathered", "gather", "gather*", "equation", "equation*", "multline", "multline*", "displaymath", "math"}
# Las letras de cada estilo en Unicode (MathML ya no tiene «mathvariant»): mayúsculas, minúsculas, cifras y las que van aparte.
STYLES = {
    "mathbf": (0x1D400, 0x1D41A, 0x1D7CE, {}), "boldsymbol": (0x1D468, 0x1D482, 0x1D7CE, {}),
    "mathbb": (0x1D538, 0x1D552, 0x1D7D8, dict(zip("CHNPQRZ", "ℂℍℕℙℚℝℤ", strict=True))),
    "mathcal": (0x1D49C, 0x1D4B6, None, dict(zip("BEFHILMRego", "ℬℰℱℋℐℒℳℛℯℊℴ", strict=True))),
    "mathfrak": (0x1D504, 0x1D51E, None, dict(zip("CHIRZ", "ℭℌℑℜℨ", strict=True))),
    "mathsf": (0x1D5A0, 0x1D5BA, 0x1D7E2, {}), "mathtt": (0x1D670, 0x1D68A, 0x1D7F6, {}),
}
STYLES |= {"bm": STYLES["boldsymbol"], "pmb": STYLES["boldsymbol"], "bold": STYLES["mathbf"], "Bbb": STYLES["mathbb"],
           "mathscr": STYLES["mathcal"], "frak": STYLES["mathfrak"]}
BOLD_GREEK = {c: chr(0x1D736 + i) for i, c in enumerate("αβγδεζηθικλμνξοπρςστυφχψω")} | {c: chr(0x1D71C + i) for i, c in enumerate("ΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟΠΡϴΣΤΥΦΧΨΩ")}
_TOKEN = re.compile(r"\\[A-Za-z]+\*?|\\.|\s+|\d+(?:\.\d+)?|.", re.S)


def _tokens(tex: str) -> list[str]:
    tex = re.sub(r"(?<!\\)%[^\n]*", "", tex)  # comentarios
    out = []
    for m in _TOKEN.finditer(tex):
        token = m.group(0)
        if token.endswith("*") and token.startswith("\\") and token != "\\*" and token not in ("\\operatorname*", "\\tag*"):
            out += [token[:-1], "*"]  # «\alpha*»: el asterisco es un producto
        else:
            out.append(token)
    return out


def _mo(char: str, **attrs: str) -> str:
    extra = "".join(f' {k}="{v}"' for k, v in attrs.items())
    return f"<mo{extra}>{html.escape(char)}</mo>"


def _row(items: list[str]) -> str:
    return items[0] if len(items) == 1 else f"<mrow>{''.join(items)}</mrow>"


class _Parser:
    def __init__(self, tex: str):
        if len(tex) > MAX_LENGTH:
            raise Unknown("larga")
        self.t, self.i, self.depth = _tokens(tex), 0, 0

    # --- Lectura ---

    def peek(self) -> str:
        while self.i < len(self.t) and self.t[self.i].isspace():
            self.i += 1
        return self.t[self.i] if self.i < len(self.t) else ""

    def next(self) -> str:
        token = self.peek()
        self.i += 1
        return token

    def raw_group(self) -> str:
        """El texto literal de un argumento «{…}» (para \\text, \\begin, \\operatorname y colores)."""
        if self.next() != "{":
            raise Unknown("sin llave")
        out, level = [], 1
        while self.i < len(self.t):
            token = self.t[self.i]
            self.i += 1
            level += (token == "{") - (token == "}")
            if not level:
                return "".join(out)
            out.append(token)
        raise Unknown("sin cerrar")

    def group(self) -> str:
        """Un argumento: «{…}» o el siguiente símbolo suelto («\\frac12»)."""
        token = self.peek()
        if token == "{":
            self.i += 1
            items = self.items(("}",))
            self.i += 1
            return f"<mrow>{''.join(items)}</mrow>" if len(items) != 1 else items[0]
        if not token or token in "}&^_":
            raise Unknown("falta un argumento")
        if len(token) > 1 and token[0].isdigit():  # \frac12 es 1/2
            self.t[self.i:self.i + 1] = list(token)
        return self.atom()

    def items(self, stop: tuple[str, ...]) -> list[str]:
        """Todo hasta uno de `stop` (que no se consume); «» es el final."""
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise Unknown("demasiados niveles")
        out: list[str] = []
        while True:
            token = self.peek()
            if token in stop or not token:
                if token not in stop:
                    raise Unknown("sin cerrar")
                self.depth -= 1
                return out
            if token in ("}", "&", "\\\\", "\\end", "\\right"):
                raise Unknown(token)
            out.append(self.scripted())

    # --- Piezas ---

    def scripted(self) -> str:
        """Un átomo con sus índices, exponentes y primas."""
        token = self.peek()
        base = "<mrow></mrow>" if token in ("^", "_") else self.atom()
        name = token[1:]
        below = above = ""
        primes = 0
        while True:
            token = self.peek()
            if token in ("\\limits", "\\nolimits"):
                self.i += 1
            elif token == "'":
                self.i += 1
                primes += 1
            elif token == "_" and not below:
                self.i += 1
                below = self.group()
            elif token == "^" and not above:
                self.i += 1
                above = self.group()
            else:
                break
        if primes and not below and not above:
            return f"<mrow>{base}{_mo('′' * primes, form='postfix', lspace='0', rspace='0')}</mrow>"
        if primes:
            mark = _mo("′" * primes)
            above = f"<mrow>{mark}{above}</mrow>" if above else mark
        if not below and not above:
            return base
        limits = name in UNDER or name in ("underbrace", "overbrace", "operatorname*") or name in BIG and BIG[name] not in INTEGRALS
        tag = {(True, True): "munderover" if limits else "msubsup", (True, False): "munder" if limits else "msub",
               (False, True): "mover" if limits else "msup"}[bool(below), bool(above)]
        return f"<{tag}>{base}{below}{above}</{tag}>"

    def atom(self) -> str:
        token = self.next()
        if not token:
            raise Unknown("vacía")
        if token == "{":
            self.i -= 1
            return self.group()
        if token[0].isdigit():
            return f"<mn>{token}</mn>"
        if token[0] != "\\":
            if token.isalpha():
                return f"<mi>{token}</mi>"
            if token == "~":
                return self.space(0.33)
            if token in "}&^_":
                raise Unknown(token)
            if token in "([":
                return _mo(token, stretchy="false", form="prefix")
            if token in ")]":
                return _mo(token, stretchy="false", form="postfix")
            return _mo({"-": "−", "*": "∗", "'": "′"}.get(token, token), **({"stretchy": "false"} if token in "|/" else {}))
        return self.command(token[1:])

    @staticmethod
    def space(em: float) -> str:
        return f'<mspace width="{em}em"></mspace>'

    def delimiter(self) -> str:
        token = self.next()
        if token == ".":
            return ""
        if token.startswith("\\"):
            token = OPERATORS.get(token[1:], "")
        if not token or token not in "()[]{}|/‖⟨⟩⌊⌋⌈⌉↑↓↕⇑⇓∖<>":
            raise Unknown("delimitador")
        return {"<": "⟨", ">": "⟩"}.get(token, token)

    def styled(self, name: str) -> str:
        """\\mathbf{x}, \\mathbb{R}…: cada letra por la suya de ese estilo; lo demás, como estaba."""
        upper, lower, digit, special = STYLES[name]

        def letter(c: str) -> str:
            if c in special:
                return special[c]
            if "A" <= c <= "Z":
                return chr(upper + ord(c) - 65)
            if "a" <= c <= "z":
                return chr(lower + ord(c) - 97)
            if c.isascii() and c.isdigit() and digit:
                return chr(digit + int(c))
            return BOLD_GREEK.get(c, c) if upper in (0x1D400, 0x1D468) else c

        return re.sub(r"(<m[in]>)([^<&]+)(</m[in]>)", lambda m: m[1] + "".join(map(letter, m[2])) + m[3], self.group())

    def command(self, name: str) -> str:
        if name in LETTERS:
            # Las griegas mayúsculas van rectas en LaTeX, y los símbolos sueltos siempre.
            upright = LETTERS[name].isupper() or not LETTERS[name].isalpha()
            return f'<mi{" mathvariant=\"normal\"" if upright else ""}>{LETTERS[name]}</mi>'
        if name in BIG:
            return _mo(BIG[name])
        if name in OPERATORS:
            return _mo(OPERATORS[name], **({"stretchy": "false"} if OPERATORS[name] in "|‖{}[]⟨⟩⌊⌋⌈⌉" else {}))
        if name in FUNCTIONS:
            text = {"liminf": "lim inf", "limsup": "lim sup"}.get(name, name)
            after = "0" if self.peek() in ("(", "[", "\\left", "}", "") else ".17em"
            return _mo(text, form="prefix", lspace=".17em", rspace=after, movablelimits=str(name in UNDER).lower())
        if name in SPACES:
            return self.space(SPACES[name])
        if name in IGNORED:
            return "<mrow></mrow>"
        if name in STYLES:
            return self.styled(name)
        if name in ("frac", "dfrac", "tfrac", "cfrac"):
            top, bottom = self.group(), self.group()
            return f"<mfrac>{top}{bottom}</mfrac>" if name != "dfrac" else f'<mstyle displaystyle="true"><mfrac>{top}{bottom}</mfrac></mstyle>'
        if name in ("binom", "dbinom", "tbinom"):
            top, bottom = self.group(), self.group()
            return f'<mrow>{_mo("(")}<mfrac linethickness="0">{top}{bottom}</mfrac>{_mo(")")}</mrow>'
        if name == "sqrt":
            index = ""
            if self.peek() == "[":
                self.i += 1
                index = _row(self.items(("]",)))
                self.i += 1
            body = self.group()
            return f"<mroot>{body}{index}</mroot>" if index else f"<msqrt>{body}</msqrt>"
        if name in ACCENTS:
            body = self.group()
            mark = _mo(ACCENTS[name], stretchy=str(name in STRETCHY).lower())
            return f"<munder>{body}{mark}</munder>" if name == "underbrace" else f'<mover accent="true">{body}{mark}</mover>'
        if name in RULES:
            return f'<mrow style="{RULES[name]}">{self.group()}</mrow>'
        if name in ("overset", "stackrel", "underset"):
            mark, body = self.group(), self.group()
            return f"<munder>{body}{mark}</munder>" if name == "underset" else f"<mover>{body}{mark}</mover>"
        if name in ("xrightarrow", "xleftarrow"):
            under = ""
            if self.peek() == "[":
                self.i += 1
                under = _row(self.items(("]",)))
                self.i += 1
            arrow, over = _mo("→" if name == "xrightarrow" else "←", stretchy="true", minsize="2em"), self.group()
            return f"<munderover>{arrow}{under}{over}</munderover>" if under else f"<mover>{arrow}{over}</mover>"
        if name in TEXT:
            text = self.raw_group().replace("\\", "")
            style = {"textbf": "font-weight:bold", "textit": "font-style:italic", "emph": "font-style:italic", "texttt": "font-family:monospace"}.get(name)
            # MathML recorta los espacios de los extremos: «\text{ si }» los necesita.
            return f"<mtext{f' style=\"{style}\"' if style else ''}>{html.escape(text).replace(' ', NBSP)}</mtext>"
        if name in ("mathrm", "operatorname", "operatorname*", "mathop", "mathit"):
            text = re.sub(r"\\[,;: ]", " ", self.raw_group())
            if not re.fullmatch(r"[\w .\-'/]*", text):
                self.t[self.i:self.i] = ["{", *_tokens(text), "}"]
                return self.group()
            return f'<mi{" mathvariant=\"normal\"" if len(text) == 1 and name != "mathit" else ""}>{html.escape(text)}</mi>'
        if name in SIZES:
            size = f"{SIZES[name]}em"
            return _mo(self.delimiter(), stretchy="true", symmetric="true", minsize=size, maxsize=size)
        if name == "left":
            return self.fenced()
        if name == "begin":
            return self.environment()
        if name == "not":
            char = re.sub("<[^>]*>", "", self.atom())
            return _mo({"=": "≠", "∈": "∉", "≡": "≢", "⊂": "⊄", "⊆": "⊈", "∃": "∄", "∣": "∤"}.get(html.unescape(char), html.unescape(char) + "\u0338"))
        if name == "bmod":
            return f"<mrow>{self.space(0.22)}<mi>mod</mi>{self.space(0.22)}</mrow>"
        if name == "pmod":
            return f"<mrow>{self.space(0.5)}{_mo('(')}<mi>mod</mi>{self.space(0.33)}{self.group()}{_mo(')')}</mrow>"
        if name in ("tag", "tag*"):
            text = html.escape(self.raw_group())
            return f"<mrow>{self.space(2)}<mtext>{text if name == 'tag*' else f'({text})'}</mtext></mrow>"
        if name == "label":
            self.raw_group()
            return "<mrow></mrow>"
        if name in ("textcolor", "color"):
            self.raw_group()
            return self.group() if name == "textcolor" else "<mrow></mrow>"
        if name in ("boxed", "fbox"):
            return f'<mrow style="border:1px solid;padding:.25em .4em">{self.group()}</mrow>'
        if name in ("mathstrut", "strut"):
            return "<mrow></mrow>"
        if name in ("phantom", "hphantom", "vphantom"):
            return f"<mphantom>{self.group()}</mphantom>"
        raise Unknown(f"\\{name}")

    def fenced(self) -> str:
        parts = [self.delimiter()]
        body: list[str] = []
        while True:
            body += self.items(("\\right", "\\middle"))
            if self.next() == "\\right":
                break
            body.append(_mo(self.delimiter(), stretchy="true", symmetric="true"))
        parts.append(self.delimiter())
        left, right = (_mo(p, stretchy="true", symmetric="true", form=form) if p else "" for p, form in zip(parts, ("prefix", "postfix"), strict=True))
        return f"<mrow>{left}{''.join(body)}{right}</mrow>"

    def rows(self, stop: str) -> list[list[str]]:
        """Filas y celdas («&» y «\\\\») hasta `stop`, que no se consume."""
        rows: list[list[str]] = [[]]
        while True:
            rows[-1].append("".join(self.items(("&", "\\\\", stop))))
            token = self.peek()
            if token == stop:
                break
            self.i += 1
            if token == "\\\\":
                rows.append([])
                if self.peek() == "[":  # «\\[4pt]»
                    while self.next() not in ("]", ""):
                        pass
        while len(rows) > 1 and not "".join(rows[-1]):
            rows.pop()  # «\\» al final de la última fila
        return rows

    def environment(self) -> str:
        name = self.raw_group()
        align: list[str] = []
        if name == "array":
            align = [{"l": "left", "c": "center", "r": "right"}[c] for c in self.raw_group() if c in "lcr"]
        elif name in ("alignat", "alignat*", "alignedat"):
            self.raw_group()
        elif name not in FENCES and name not in ALIGNED and name not in GATHERED:
            raise Unknown(name)
        self.t[self.i:] = [t for t in self.t[self.i:] if t != "\\hline"]
        rows = self.rows("\\end")
        self.i += 1
        if self.raw_group() != name:
            raise Unknown("entorno sin cerrar")
        left, right = FENCES.get(name, ("", ""))
        table = _mtable(rows, name, align)
        if not left and not right:
            return table
        return (f"<mrow>{_mo(left, stretchy='true', symmetric='true', form='prefix') if left else ''}{table}"
                f"{_mo(right, stretchy='true', symmetric='true', form='postfix') if right else ''}</mrow>")


def _mtable(rows: list[list[str]], name: str, align: list[str]) -> str:
    def style(column: int) -> str:
        if name in ALIGNED:  # derecha e izquierda alrededor del «&», pegadas
            return "text-align:right;padding:.25em 0 .25em 1em" if column % 2 == 0 else "text-align:left;padding:.25em 0"
        if name.endswith("cases"):
            return "text-align:left;padding:.15em .8em .15em .1em"
        return f"text-align:{align[column] if column < len(align) else 'center'};padding:.2em .45em"

    body = "".join("<mtr>" + "".join(f'<mtd style="{style(n)}">{cell}</mtd>' for n, cell in enumerate(row)) + "</mtr>" for row in rows)
    return f'<mtable{" displaystyle=\"true\"" if name in ALIGNED or name in GATHERED else ""}>{body}</mtable>'


def mathml(tex: str, display: bool = False) -> str:
    """La fórmula en MathML. `Unknown` si lleva algo que no se entiende."""
    parser = _Parser(tex.strip())
    try:
        if display and re.search(r"\\\\|(?<!\\)&", tex) and not re.search(r"\\begin\b", tex):
            parser.t.append("\\end")  # «a &= b \\ c &= d» suelto, sin su «aligned»
            body = _mtable(parser.rows("\\end"), "aligned" if re.search(r"(?<!\\)&", tex) else "gathered", [])
        else:
            body = "".join(parser.items(("",)))
    except RecursionError as exc:
        raise Unknown("demasiados niveles") from exc
    if not body:
        raise Unknown("vacía")
    return f'<math{" display=\"block\"" if display else ""}><mrow>{body}</mrow></math>'
