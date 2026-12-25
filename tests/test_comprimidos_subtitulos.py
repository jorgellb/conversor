"""F6-E (7.13, D-217): comprimidos con libarchive (16.4: ZIP con «../») y subtítulos con pysubs2."""
from __future__ import annotations

import base64
import io
import os
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest

from core.errors import ToolError
from test_media_tools import _rar4
from contexto import make_ctx, run  # noqa: F401  (fixture)

libarchive = pytest.importorskip("libarchive")


def _write(tmp_path: Path, name: str, data: bytes | str) -> Path:
    path = tmp_path / name
    path.write_bytes(data.encode() if isinstance(data, str) else data)
    return path


def _names(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as zf:
        return sorted(zf.namelist())


def _seven_zip(tmp_path: Path, files: dict[str, bytes]) -> Path:
    path = tmp_path / "copia.7z"
    with libarchive.file_writer(str(path), "7zip") as archive:
        for name, data in files.items():
            archive.add_file_from_memory(name, len(data), data)
    return path


def _tar(tmp_path: Path, name: str, mode: str, members: list[tarfile.TarInfo | tuple[str, bytes]]) -> Path:
    path = tmp_path / name
    with tarfile.open(path, mode) as tf:
        for m in members:
            if isinstance(m, tarfile.TarInfo):
                tf.addfile(m)
            else:
                info = tarfile.TarInfo(m[0])
                info.size, info.mtime = len(m[1]), 1_700_000_000
                tf.addfile(info, io.BytesIO(m[1]))
    return path


def test_the_encryption_check_survives_high_memory_addresses(tmp_path):
    """El puntero se pasaba cortado a 32 bits y el proceso moría si la memoria estaba por encima de 4 GB (D-376)."""
    code = """
import sys
from types import SimpleNamespace
from pathlib import Path
import zipfile, libarchive
from tools.utils import comprimidos
with libarchive.file_reader(sys.argv[1]) as archive:
    print(max(entry._entry_p for entry in archive) >> 32 > 0)
with zipfile.ZipFile(sys.argv[2], "w") as zf:
    print(comprimidos.extract(SimpleNamespace(tool="tar-a-zip"), Path(sys.argv[1]), zf, None)["files"])
"""
    tar = _tar(tmp_path, "a.tar", "w", [("a.txt", b"uno"), ("b.txt", b"dos")])
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p), "GLIBC_TUNABLES": "glibc.malloc.mmap_threshold=64"}
    done = subprocess.run([sys.executable, "-c", code, str(tar), str(tmp_path / "a.zip")], env=env, capture_output=True, text=True, timeout=60)
    assert (done.returncode, done.stdout.split()) == (0, ["True", "2"]), done.stderr


def test_rar_7z_and_tar_to_zip(make_ctx, tmp_path):
    rar = _write(tmp_path, "fotos.rar", _rar4({"a.txt": b"uno", "sub/b.txt": b"dos"}))
    out = run("rar-a-zip", make_ctx("rar-a-zip", [rar]))
    assert out[0]["name"] == "fotos.zip" and _names(Path(out[0]["path"])) == ["a.txt", "sub/b.txt"]
    assert out[0]["note"].startswith("2 archivo(s) en 1 carpeta(s)")
    seven = _seven_zip(tmp_path, {"datos/ñandú.csv": b"x,y\n", "léeme.txt": b"hola"})
    out = run("7z-a-zip", make_ctx("7z-a-zip", [seven]))
    with zipfile.ZipFile(out[0]["path"]) as zf:
        assert sorted(zf.namelist()) == ["datos/ñandú.csv", "léeme.txt"] and zf.read("léeme.txt") == b"hola"
    for name, mode in (("copia.tar", "w"), ("copia.tar.gz", "w:gz"), ("copia.tgz", "w:gz"), ("copia.tar.bz2", "w:bz2"), ("copia.tar.xz", "w:xz")):
        src = _tar(tmp_path, name, mode, [("x/1.txt", b"1"), ("2.txt", b"22")])
        out = run("tar-a-zip", make_ctx("tar-a-zip", [src]))
        assert out[0]["name"] == "copia.zip", name
        with zipfile.ZipFile(out[0]["path"]) as zf:
            assert sorted(zf.namelist()) == ["2.txt", "x/1.txt"] and zf.getinfo("2.txt").date_time[0] == 2023


def test_traversal_links_and_devices_never_escape(make_ctx, tmp_path):
    """16.4: «../», rutas absolutas, letras de unidad y barras invertidas quedan dentro; enlaces y dispositivos, fuera."""
    link = tarfile.TarInfo("enlace")
    link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
    hard = tarfile.TarInfo("duro")
    hard.type, hard.linkname = tarfile.LNKTYPE, "../../etc/shadow"
    dev = tarfile.TarInfo("disp")
    dev.type = tarfile.CHRTYPE
    src = _tar(tmp_path, "malo.tar", "w", [("../../etc/cron.d/x", b"a"), ("/abs/y", b"b"), (r"C:\win\z.txt", b"c"), link, hard, dev])
    out = run("tar-a-zip", make_ctx("tar-a-zip", [src]))
    names = _names(Path(out[0]["path"]))
    assert all(not n.startswith(("/", "..")) and ".." not in n.split("/") and "\\" not in n for n in names)
    assert sorted(names) == ["abs/y", "etc/cron.d/x", "win/z.txt"]
    assert "3 enlace(s) o archivo(s) especiales" in out[0]["note"] and "3 ruta(s) peligrosas" in out[0]["note"]
    zipped = tmp_path / "salto.zip"
    with zipfile.ZipFile(zipped, "w") as zf:
        zf.writestr("../../fuera.txt", b"x")
    out = run("extraer-archivo-online", make_ctx("extraer-archivo-online", [zipped]))
    assert [o["name"] for o in out] == ["fuera.txt"] and not (tmp_path.parent / "fuera.txt").exists()


def test_extract_lists_files_and_zip(make_ctx, tmp_path):
    src = _write(tmp_path, "paquete.zip", b"")
    with zipfile.ZipFile(src, "w") as zf:
        zf.writestr("a/informe.pdf", b"%PDF-1.4 uno")
        zf.writestr("b/informe.pdf", b"%PDF-1.4 dos")
        zf.writestr("notas.txt", b"hola")
    out = run("extraer-archivo-online", make_ctx("extraer-archivo-online", [src]))
    assert [o["name"] for o in out] == ["a_informe.pdf", "b_informe.pdf", "notas.txt", "paquete-extraido.zip"]
    assert Path(out[1]["path"]).read_bytes() == b"%PDF-1.4 dos" and out[0]["note"].startswith("3 archivo(s) en 2 carpeta(s)")
    many = _write(tmp_path, "muchos.zip", b"")
    with zipfile.ZipFile(many, "w") as zf:
        for i in range(60):
            zf.writestr(f"{i}.txt", b"x")
    out = run("extraer-archivo-online", make_ctx("extraer-archivo-online", [many]))
    assert [o["name"] for o in out] == ["muchos-extraido.zip"] and "más de 50 archivos" in out[0]["note"]


def test_encrypted_zip_needs_password(make_ctx, tmp_path):
    seven = tmp_path / "cifrado.zip"
    with libarchive.file_writer(str(seven), "zip", options="encryption=traditional", passphrase="clave") as archive:
        archive.add_file_from_memory("secreto.txt", 6, b"secret")
    with pytest.raises(ToolError) as err:
        run("extraer-archivo-online", make_ctx("extraer-archivo-online", [seven]))
    assert err.value.code == "PASSWORD_REQUIRED" and err.value.detail == "archive_password"
    with pytest.raises(ToolError) as err:
        run("extraer-archivo-online", make_ctx("extraer-archivo-online", [seven], secrets={"contrasena": "mala"}))
    assert err.value.code == "WRONG_PASSWORD"
    out = run("extraer-archivo-online", make_ctx("extraer-archivo-online", [seven], secrets={"contrasena": "clave"}))
    assert Path(out[0]["path"]).read_bytes() == b"secret"


# Hecho con crear-zip (D-470), que cifra en el navegador: AES-256 como el de WinZip y 7-Zip.
_AES_ZIP = (
    "UEsDBDMAAQhjAABwsVwAAAAAMgAAACwBAAATABQAQcOxby9jdWVudGFzIMOxLmNzdlVUBQABwK0JagGZBwACAEFFAwgAHvuo5hXP0yzdPnTeF+ZowFjNvqES"
    "RVaSHPbmF10JF9yqN2xgWYjvXRh6jLTW4Djpg9FQSwMEMwABCGMAAHCxXAAAAAAgAAAABAAAAAgAFABub3RhLnR4dFVUBQABwK0JagGZBwACAEFFAwAA9w4r"
    "p3RiSZzRbdY+5S1OyQayCBfnOCAb2ZfzyMmVm7ZQSwECPwMzAAEIYwAAcLFcAAAAADIAAAAsAQAAEwAUAAAAAAAAAAAApIEAAAAAQcOxby9jdWVudGFzIMOx"
    "LmNzdlVUBQABwK0JagGZBwACAEFFAwgAUEsBAj8DMwABCGMAAHCxXAAAAAAgAAAABAAAAAgAFAAAAAAAAAAAAKSBdwAAAG5vdGEudHh0VVQFAAHArQlqAZkH"
    "AAIAQUUDAABQSwUGAAAAAAIAAgCfAAAA0QAAAAAA"
)


def test_the_zips_encrypted_by_crear_zip_open_here(make_ctx, tmp_path):
    src = _write(tmp_path, "cifrado.zip", base64.b64decode(_AES_ZIP))
    for secrets, code in (({}, "PASSWORD_REQUIRED"), ({"contrasena": "clave ñ €1"}, "WRONG_PASSWORD")):
        with pytest.raises(ToolError) as err:
            run("extraer-archivo-online", make_ctx("extraer-archivo-online", [src], secrets=secrets))
        assert err.value.code == code
    out = run("extraer-archivo-online", make_ctx("extraer-archivo-online", [src], secrets={"contrasena": "Clave ñ €1"}))
    assert [o["name"] for o in out] == ["cuentas ñ.csv", "nota.txt", "cifrado-extraido.zip"]
    assert Path(out[0]["path"]).read_text() == "nombre;importe\n" * 20 and Path(out[1]["path"]).read_text() == "hola"


def test_bomb_and_corrupt(make_ctx, tmp_path, monkeypatch):
    from tools.utils import comprimidos

    monkeypatch.setattr(comprimidos, "RATIO_FLOOR", 1000)
    bomb = _tar(tmp_path, "bomba.tar.gz", "w:gz", [("cero.bin", bytes(5_000_000))])
    with pytest.raises(ToolError) as err:
        run("tar-a-zip", make_ctx("tar-a-zip", [bomb]))
    assert err.value.code == "LIMIT_EXCEEDED"
    with pytest.raises(ToolError) as err:
        run("7z-a-zip", make_ctx("7z-a-zip", [_write(tmp_path, "roto.7z", b"7z\xbc\xaf\x27\x1c" + bytes(30))]))
    assert err.value.code == "CORRUPT_FILE"


# --- Subtítulos -------------------------------------------------------------------------------------------------------

SRT = ("1\r\n00:00:01,000 --> 00:00:02,500\r\nHola <i>mundo</i>\r\n\r\n"
       "2\r\n00:00:03,000 --> 00:00:04,000\r\n<b>Año</b> --> nuevo\r\nsegunda línea\r\n")
ASS = r"""[Script Info]
ScriptType: v4.00+

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,20,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,2,2,2,10,10,10,1
Style: Cursiva,Arial,20,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,-1,0,0,100,100,0,0,1,2,2,2,10,10,10,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:03.00,0:00:04.00,Cursiva,,0,0,0,,en cursiva
Dialogue: 0,0:00:01.00,0:00:02.50,Default,,0,0,0,,Hola {\b1}mundo{\b0} & {\c&H0000FF&}rojo\Nsegunda
Comment: 0,0:00:02.00,0:00:03.00,Default,,0,0,0,,comentario
Dialogue: 0,0:00:04.00,0:00:05.00,Default,,0,0,0,,{\p1}m 0 0 l 100 0 100 100{\p0}
Dialogue: 0,0:00:01.50,0:00:03.00,Default,,0,0,0,,{\pos(10,10)\i1}cartel
"""


def test_srt_to_vtt_and_back(make_ctx, tmp_path):
    out = run("srt-a-vtt", make_ctx("srt-a-vtt", [_write(tmp_path, "peli.srt", SRT)]))
    vtt = Path(out[0]["path"]).read_text()
    assert out[0]["name"] == "peli.vtt" and vtt.startswith("WEBVTT\n\n1\n00:00:01.000 --> 00:00:02.500\nHola <i>mundo</i>\n")
    assert "<b>Año</b> --&gt; nuevo\nsegunda línea" in vtt
    vtt_file = _write(tmp_path, "peli.vtt", vtt.replace("00:00:01.000 --> 00:00:02.500", "00:00:01.000 --> 00:00:02.500 align:start"))
    back = run("vtt-a-srt", make_ctx("vtt-a-srt", [vtt_file]))
    srt = Path(back[0]["path"]).read_bytes().decode()
    assert srt.startswith("1\r\n00:00:01,000 --> 00:00:02,500\r\nHola <i>mundo</i>\r\n") and "ajustes de posición" in back[0]["note"]
    plain = run("vtt-a-srt", make_ctx("vtt-a-srt", [vtt_file], {"etiquetas": "quitar"}))
    assert "<i>" not in Path(plain[0]["path"]).read_text()


def test_ass_to_srt_sorted_styles_and_no_drawings(make_ctx, tmp_path):
    out = run("ass-a-srt", make_ctx("ass-a-srt", [_write(tmp_path, "anime.ass", ASS)]))
    srt = Path(out[0]["path"]).read_bytes().decode().replace("\r\n", "\n")
    assert srt == ("1\n00:00:01,000 --> 00:00:02,500\nHola <b>mundo</b> & rojo\nsegunda\n\n"
                   "2\n00:00:01,500 --> 00:00:03,000\n<i>cartel</i>\n\n"
                   "3\n00:00:03,000 --> 00:00:04,000\n<i>en cursiva</i>\n")
    assert "2 comentario(s) o dibujo(s)" in out[0]["note"] and "3 subtítulos" in out[0]["note"]


def test_bad_subtitles(make_ctx, tmp_path):
    with pytest.raises(ToolError) as err:
        run("srt-a-vtt", make_ctx("srt-a-vtt", [_write(tmp_path, "vacio.srt", "esto no son subtítulos\n")]))
    assert err.value.code == "CORRUPT_FILE"


# --- Revisión de F6-E (D-221) -----------------------------------------------------------------------------------------


def test_non_utf8_names_long_names_and_display_collisions(make_ctx, tmp_path):
    cp437 = tmp_path / "viejo.zip"
    with zipfile.ZipFile(cp437, "w") as zf:
        zf.writestr("cafX.txt", b"hola")
    # «café» en CP437 (0x82), sin la marca de UTF-8, como lo guardan el Explorador de Windows y los compresores antiguos.
    cp437.write_bytes(cp437.read_bytes().replace(b"cafX.txt", b"caf\x82.txt"))

    out = run("extraer-archivo-online", make_ctx("extraer-archivo-online", [cp437]))
    assert out[0]["name"] == "café.txt"
    long = tmp_path / "largo.tar"
    with tarfile.open(long, "w", format=tarfile.PAX_FORMAT) as tf:
        info = tarfile.TarInfo("d/" + "n" * 3000 + ".txt")
        info.size = 1
        tf.addfile(info, io.BytesIO(b"x"))
    out = run("tar-a-zip", make_ctx("tar-a-zip", [long]))
    [name] = _names(Path(out[0]["path"]))
    assert all(len(p.encode()) <= 255 for p in name.split("/")) and name.endswith("~.txt")
    clash = tmp_path / "choque.zip"
    with zipfile.ZipFile(clash, "w") as zf:
        zf.writestr("a/x.txt", b"1")
        zf.writestr("b/x.txt", b"2")
        zf.writestr("a_x.txt", b"3")
    out = run("extraer-archivo-online", make_ctx("extraer-archivo-online", [clash]))
    shown = [o["name"] for o in out[:-1]]
    assert len(set(n.lower() for n in shown)) == 3


def test_encrypted_7z_and_wrong_formats(make_ctx, tmp_path):
    seven = tmp_path / "secreto.7z"
    try:
        with libarchive.file_writer(str(seven), "7zip", options="encryption=aes256", passphrase="clave") as archive:
            archive.add_file_from_memory("a.txt", 4, b"hola")
    except libarchive.ArchiveError:
        pytest.skip("este libarchive no escribe 7z cifrados")
    for secrets in ({}, {"contrasena": "clave"}):
        with pytest.raises(ToolError) as err:
            run("7z-a-zip", make_ctx("7z-a-zip", [seven], secrets=secrets))
        assert err.value.detail == "archive_encrypted_unsupported"


def test_plain_gz_and_mtree_are_not_archives(make_ctx, tmp_path):
    import gzip

    plain = _write(tmp_path, "datos.gz", gzip.compress(b"a,b,c\n1,2,3\n"))
    mtree = _write(tmp_path, "m.gz", gzip.compress(b"#mtree\n./passwd type=file contents=/etc/passwd\n"))
    for src in (plain, mtree):
        with pytest.raises(ToolError) as err:
            run("tar-a-zip", make_ctx("tar-a-zip", [src]))
        assert err.value.detail == "archive_format"
    zipped = tmp_path / "z.zip"
    with zipfile.ZipFile(zipped, "w") as zf:
        zf.writestr("a.txt", b"x")
    with pytest.raises(ToolError) as err:
        run("rar-a-zip", make_ctx("rar-a-zip", [_write(tmp_path, "z.rar", zipped.read_bytes())]))
    assert err.value.detail == "archive_format"


def test_youtube_vtt_entities_and_ass_weights(make_ctx, tmp_path):
    yt = ("WEBVTT\nKind: captions\n\n00:00:00.030 --> 00:00:02.270 align:start position:0%\n"
          "hola<00:00:00.539><c> a</c><00:00:00.900><c> todos</c>\n\n"
          "00:00:02.270 --> 00:00:04.000\nbienvenidos &amp; gracias\n\n00:00:04.000 --> 00:00:05.000\nfin &lt;3\n")
    out = run("vtt-a-srt", make_ctx("vtt-a-srt", [_write(tmp_path, "yt.vtt", yt)]))
    srt = Path(out[0]["path"]).read_bytes().decode().replace("\r\n", "\n")
    assert "hola a todos" in srt and "bienvenidos & gracias" in srt and "fin <3" in srt and out[0]["note"].startswith("3 subtítulos")
    ass = ASS.replace("Hola {\\b1}mundo{\\b0} & {\\c&H0000FF&}rojo\\Nsegunda", "{\\b700}peso{\\b400} normal {\\b1}neg{\\r}reset")
    out = run("ass-a-srt", make_ctx("ass-a-srt", [_write(tmp_path, "pesos.ass", ass)]))
    srt = Path(out[0]["path"]).read_bytes().decode()
    assert "<b>peso</b> normal <b>neg</b>reset" in srt


def _convert(make_ctx, tmp_path, tool, name, content):
    path = tmp_path / name
    path.write_bytes(content if isinstance(content, bytes) else content.encode())
    out = run(tool, make_ctx(tool, [path]))
    return Path(out[0]["path"]).read_bytes().decode().replace("\r\n", "\n"), out[0]["note"]


def test_youtube_scrolling_captions_say_each_sentence_once(make_ctx, tmp_path):
    # Como los descarga yt-dlp: cada subtítulo repite la línea anterior y entre los dos hay otro de 10 ms.
    set_ = " align:start position:0%"
    vtt = ("WEBVTT\nKind: captions\nLanguage: es\n\n"
           f"00:00:00.160 --> 00:00:02.389{set_}\n \nhola<00:00:00.480><c> a</c><00:00:00.640><c> todos</c>\n\n"
           f"00:00:02.389 --> 00:00:02.399{set_}\nhola a todos\n \n\n"
           f"00:00:02.399 --> 00:00:05.110{set_}\nhola a todos\nbienvenidos<00:00:02.879><c> al</c><00:00:03.200><c> canal</c>\n\n"
           f"00:00:05.110 --> 00:00:05.120{set_}\nbienvenidos al canal\n \n\n"
           f"00:00:07.000 --> 00:00:08.000{set_}\nbienvenidos al canal\n")
    srt, note = _convert(make_ctx, tmp_path, "vtt-a-srt", "yt.vtt", vtt)
    assert srt == ("1\n00:00:00,160 --> 00:00:02,399\nhola a todos\n\n2\n00:00:02,399 --> 00:00:05,120\nbienvenidos al canal\n\n"
                   "3\n00:00:07,000 --> 00:00:08,000\nbienvenidos al canal\n")  # esta la dice otra vez, tras una pausa
    assert note.startswith("3 subtítulos") and "una sola vez" in note
    # Un WebVTT hecho a mano que repite una frase no es uno de esos.
    plain = "WEBVTT\n\n00:01.000 --> 00:02.000\nNo.\n\n00:02.000 --> 00:03.000\nNo.\n"
    assert _convert(make_ctx, tmp_path, "vtt-a-srt", "no.vtt", plain)[0].count("No.") == 2


def test_vtt_cue_names_are_not_text(make_ctx, tmp_path):
    uid = "0a1b2c3d-1111-2222-3333-444455556666"
    vtt = (f"WEBVTT\n\n{uid}/10-0\n00:00:01.000 --> 00:00:02.000\n<v Ana López>Buenos <i.fuerte>días</i></v>\n\n"
           f"{uid}/11-0\n00:00:03.000 --> 00:00:04.000\n<v Luis>Nací en\n1999</v>\n\nintro\n00:05.000 --> 00:06.000\nFin\n")
    srt, _ = _convert(make_ctx, tmp_path, "vtt-a-srt", "teams.vtt", vtt)
    assert srt == ("1\n00:00:01,000 --> 00:00:02,000\nBuenos <i>días</i>\n\n2\n00:00:03,000 --> 00:00:04,000\nNací en\n1999\n\n"
                   "3\n00:00:05,000 --> 00:00:06,000\nFin\n")


def test_old_srt_keeps_italics_position_and_alphabet(make_ctx, tmp_path):
    srt = "1\r00:00:01,000 --> 00:00:02,000\r{\\an8}<I>Arriba</I><br><FONT COLOR=\"red\">rojo</FONT>\r\r2\r00:00:03,000 --> 00:00:04,000\r{risas}\r"
    vtt, _ = _convert(make_ctx, tmp_path, "srt-a-vtt", "mac.srt", srt)
    assert vtt == ("WEBVTT\n\n1\n00:00:01.000 --> 00:00:02.000 line:0\n<i>Arriba</i>\nrojo\n\n"
                   "2\n00:00:03.000 --> 00:00:04.000\n{risas}\n")
    russian = "1\n00:00:01,000 --> 00:00:02,000\nПривет, как дела сегодня?\n\n2\n00:00:03,000 --> 00:00:04,000\nХорошо, спасибо большое\n"
    assert "Привет, как дела сегодня?" in _convert(make_ctx, tmp_path, "srt-a-vtt", "ru.srt", russian.encode("cp1251"))[0]


def test_ass_effects_become_one_subtitle(make_ctx, tmp_path):
    line = "Dialogue: {},0:00:{},0:00:{},Default,,0,0,0,{},{}\n".format
    events = (line(0, "01.00", "02.00", "", r"{\blur4}ESCUELA") + line(1, "01.00", "02.00", "", r"{\b1}ESCUELA")  # capas de un cartel
              + line(0, "03.00", "03.04", "", r"{\pos(1,1)}BAR") + line(0, "03.04", "03.08", "", r"{\pos(2,1)}BAR")  # y su movimiento
              + line(0, "03.08", "05.00", "", r"{\pos(3,1)}BAR")
              + line(0, "06.00", "07.00", "", "No.") + line(0, "07.00", "08.00", "", "No.")  # dos frases iguales seguidas
              + line(0, "10.00", "12.00", "karaoke", r"{\k20}kimi {\k30}no {\k150}na").replace("Dialogue", "Comment")
              + line(0, "10.00", "10.20", "fx", r"{\t(0,1)}kimi") + line(0, "10.20", "10.50", "fx", "no") + line(0, "10.50", "12.00", "fx", "na")
              + line(0, "13.00", "14.00", "template syl", "!retime()!").replace("Dialogue", "Comment"))
    srt, note = _convert(make_ctx, tmp_path, "ass-a-srt", "cartel.ass", ASS[:ASS.index("Dialogue:")] + events)
    assert [b.split("\n", 1)[1].strip() for b in srt.split("\n\n")] == [
        "00:00:01,000 --> 00:00:02,000\nESCUELA", "00:00:03,000 --> 00:00:05,000\nBAR", "00:00:06,000 --> 00:00:07,000\nNo.",
        "00:00:07,000 --> 00:00:08,000\nNo.", "00:00:10,000 --> 00:00:12,000\nkimi no na"]
    assert "6 línea(s) repetidas" in note and "1 comentario(s)" in note
