"""dividir-csv (D-483): cada fila va entera a un archivo, tal como estaba escrita."""
from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from contexto import make_ctx, run  # noqa: F401  (fixture)

from core.errors import ErrorCode, ToolError, message

HEAD = "Código;Provincia;Importe\r\n"


def _split(make_ctx, path: Path, **options) -> tuple[dict[str, bytes], str]:  # noqa: F811
    out = run("dividir-csv", make_ctx("dividir-csv", [path], options))
    files = {o["name"]: Path(o["path"]).read_bytes() for o in out if not o["name"].endswith(".zip")}
    if out[-1]["name"].endswith(".zip"):
        with zipfile.ZipFile(out[-1]["path"]) as zf:
            assert sorted(zf.read(n) for n in zf.namelist()) == sorted(files.values()) or not files
    return files, out[0]["note"]


def _csv(tmp_path: Path, rows: int, name: str = "ventas.csv") -> Path:
    path = tmp_path / name
    path.write_bytes((HEAD + "".join(f"{i:05d};Cádiz;{i},50\r\n" for i in range(rows))).encode())
    return path


def test_every_so_many_rows_with_the_headings_in_each(make_ctx, tmp_path):  # noqa: F811
    files, note = _split(make_ctx, _csv(tmp_path, 25), filas=10)
    assert list(files) == ["ventas-1.csv", "ventas-2.csv", "ventas-3.csv"] and note == "25 filas repartidas en 3 archivos."
    assert all(f.decode().startswith(HEAD) for f in files.values())
    assert [f.count(b"\r\n") - 1 for f in files.values()] == [10, 10, 5]
    assert files["ventas-3.csv"].decode() == HEAD + "".join(f"{i:05d};Cádiz;{i},50\r\n" for i in range(20, 25)), "ceros, comas y tildes como estaban"


def test_into_equal_parts(make_ctx, tmp_path):  # noqa: F811
    files, _ = _split(make_ctx, _csv(tmp_path, 11), modo="partes", partes=3)
    assert sorted(f.count(b"\r\n") - 1 for f in files.values()) == [3, 4, 4]
    files, note = _split(make_ctx, _csv(tmp_path, 2, "dos.csv"), modo="partes", partes=5)
    assert len(files) == 2, "ningún archivo sale vacío"
    assert _split(make_ctx, _csv(tmp_path, 1, "una.csv"), modo="partes")[1] == "Todas las filas van en un archivo: no había nada que dividir."


@pytest.mark.parametrize("wanted", ["Provincia", " provincia ", "B", "b", "2"])
def test_one_file_for_each_value(make_ctx, tmp_path, wanted):  # noqa: F811
    path = tmp_path / "clientes.csv"
    path.write_text(HEAD + "1;Madrid;1\r\n2;MADRID ;2\r\n3;A Coruña/Lugo;3\r\n4;;4\r\n5;madrid;5\r\n6\r\n", encoding="utf-8", newline="")
    files, note = _split(make_ctx, path, modo="columna", columna=wanted)
    assert {n: f.decode().removeprefix(HEAD).count("\r\n") for n, f in files.items()} == {
        "clientes-Madrid.csv": 3, "clientes-A Coruña Lugo.csv": 1, "clientes-sin valor.csv": 2}
    assert note == "6 filas repartidas en 3 archivos."


def test_two_names_that_are_the_same_without_accents(make_ctx, tmp_path):  # noqa: F811
    path = tmp_path / "a.csv"
    path.write_text("id;ciudad\n1;Ávila\n2;Avila\n3;Ávila\n", encoding="utf-8")
    files, _ = _split(make_ctx, path, modo="columna", columna="ciudad")
    assert files == {"a-Ávila.csv": "id;ciudad\n1;Ávila\n3;Ávila\n".encode(), "a-Avila.csv": b"id;ciudad\n2;Avila\n"}


@pytest.mark.parametrize(("codec", "bom"), [("cp1252", b""), ("utf-8", b"\xef\xbb\xbf"), ("utf-16-le", b"\xff\xfe")])
def test_the_encoding_does_not_change(make_ctx, tmp_path, codec, bom):  # noqa: F811
    text = "año;señal\r\n2024;«sí»\r\n2025;¿no?\r\n"
    path = tmp_path / "a.csv"
    path.write_bytes(bom + text.encode(codec))
    files, _ = _split(make_ctx, path, modo="columna", columna="año")
    assert files["a-2025.csv"] == bom + "año;señal\r\n2025;¿no?\r\n".encode(codec)
    assert list(_split(make_ctx, path, modo="columna", columna="señal")[0]) == ["a-«sí».csv", "a-¿no.csv"]


def test_a_cell_with_line_breaks_and_quotes_is_one_row(make_ctx, tmp_path):  # noqa: F811
    rows = ['1,"calle Mayor, 3\nbajo","dijo ""hola"""\n', "2,x,y\n", '3,"a\n\nb",z\n']
    path = tmp_path / "a.csv"
    path.write_text("id,dir,nota\n" + "".join(rows), encoding="utf-8")
    files, _ = _split(make_ctx, path, filas=1)
    assert [f.decode() for f in files.values()] == ["id,dir,nota\n" + r for r in rows]


def test_what_is_above_the_table_goes_in_every_file(make_ctx, tmp_path):  # noqa: F811
    top = "sep=;\r\nExtracto de cuenta\r\n\r\nFecha;Concepto;Importe\r\n"
    path = tmp_path / "banco.csv"
    path.write_text(top + "1/1;a;2\r\n2/1;b;3\r\n\r\n", encoding="utf-8", newline="")
    files, note = _split(make_ctx, path, filas=1)
    assert [f.decode() for f in files.values()] == [top + "1/1;a;2\r\n", top + "2/1;b;3\r\n"] and note.startswith("2 filas")


def test_without_headings(make_ctx, tmp_path):  # noqa: F811
    path = tmp_path / "a.csv"
    path.write_text("1,a\n2,b\n3,a", encoding="utf-8")
    files, _ = _split(make_ctx, path, modo="columna", columna="B", encabezado=False)
    assert files == {"a-a.csv": b"1,a\n3,a\n", "a-b.csv": b"2,b\n"}


def test_a_quote_nobody_closes(make_ctx, tmp_path):  # noqa: F811
    """Con unas comillas de pulgadas al principio de una celda, todo lo que sigue sería una sola fila."""
    path = tmp_path / "a.csv"
    path.write_text("id;medida\n" + "".join(f'{i};{chr(34) if i == 5 else ""}12\n' for i in range(5000)), encoding="utf-8")
    files, note = _split(make_ctx, path, filas=1000)
    assert len(files) == 5 and note == "5000 filas repartidas en 5 archivos."


def test_many_files_come_in_a_zip(make_ctx, tmp_path):  # noqa: F811
    [out] = run("dividir-csv", make_ctx("dividir-csv", [_csv(tmp_path, 45)], {"filas": 1}))
    assert out["name"] == "ventas-dividido.zip" and out["note"] == "45 filas repartidas en 45 archivos."
    with zipfile.ZipFile(out["path"]) as zf:
        assert zf.namelist()[0] == "ventas-01.csv" and len(zf.namelist()) == 45


@pytest.mark.parametrize(("text", "options", "code", "detail"), [
    (HEAD, {}, ErrorCode.CORRUPT_FILE, "split_empty"),
    ("  \n", {}, ErrorCode.CORRUPT_FILE, "split_empty"),
    (HEAD + "1;2;3\n", {"modo": "columna"}, ErrorCode.INVALID_OPTIONS, "split_column_missing"),
    (HEAD + "1;2;3\n", {"modo": "columna", "columna": "País"}, ErrorCode.INVALID_OPTIONS, "split_column:País>Código, Provincia, Importe"),
    (HEAD + "1;2;3\n" * 501, {"filas": 1}, ErrorCode.LIMIT_EXCEEDED, "split_parts:501>500"),
    (HEAD + "".join(f"{i};2;3\n" for i in range(600)), {"modo": "columna", "columna": "A"}, ErrorCode.LIMIT_EXCEEDED, "split_parts:501>500"),
])
def test_what_cannot_be_split_says_why(make_ctx, tmp_path, text, options, code, detail):  # noqa: F811
    path = tmp_path / "a.csv"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ToolError) as err:
        run("dividir-csv", make_ctx("dividir-csv", [path], options))
    assert (err.value.code, err.value.detail) == (code, detail)
    assert "{" not in message(code, "es", detail) and "{" not in message(code, "en", detail)
