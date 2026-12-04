"""
Уровень 2. Распаковка архивов.

Архивы НЕ лежат в репозитории бинарниками — они собираются в тесте.
Так видно, что именно внутри, и легко сделать «плохой» архив для проверки защиты.
"""
import io
import sys
import tarfile
import zipfile

import pytest

import main
from helpers import norm


def make_zip(path, files):
    with zipfile.ZipFile(path, "w") as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return path


def make_tar(path, files, mode="w:gz"):
    with tarfile.open(path, mode) as tf:
        for name, content in files.items():
            data = content.encode() if isinstance(content, str) else content
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    return path


def list_files(root):
    return norm(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file())


# ------------------------------------------------------------
# Позитивные сценарии
# ------------------------------------------------------------
def test_zip_is_extracted_and_removed(empty_docs_dir):
    archive = make_zip(empty_docs_dir / "docs.zip", {"отчет.txt": "1", "папка/план.txt": "2"})

    count = main.extract_archive(str(archive), str(empty_docs_dir))

    assert count >= 2
    assert not archive.exists()
    assert list_files(empty_docs_dir) == ["отчет.txt", "папка/план.txt"]


@pytest.mark.parametrize("name, mode", [("docs.tar.gz", "w:gz"), ("docs.tgz", "w:gz"), ("docs.tar", "w")])
def test_tar_variants_are_extracted(empty_docs_dir, name, mode):
    archive = make_tar(empty_docs_dir / name, {"бюджет.xlsx": "x"}, mode)

    main.extract_archive(str(archive), str(empty_docs_dir))

    assert list_files(empty_docs_dir) == ["бюджет.xlsx"]


def test_7z_is_extracted(empty_docs_dir):
    py7zr = pytest.importorskip("py7zr")
    archive = empty_docs_dir / "docs.7z"
    with py7zr.SevenZipFile(archive, "w") as sz:
        sz.writestr("содержимое", "договор.pdf")

    main.extract_archive(str(archive), str(empty_docs_dir))

    assert list_files(empty_docs_dir) == ["договор.pdf"]


def test_nested_zip_in_root_is_extracted(empty_docs_dir, tmp_path):
    inner = make_zip(tmp_path / "inner.zip", {"глубоко.txt": "1"})
    outer = make_zip(empty_docs_dir / "outer.zip", {"inner.zip": inner.read_bytes()})

    main.extract_archive(str(outer), str(empty_docs_dir))

    assert list_files(empty_docs_dir) == ["глубоко.txt"]


@pytest.mark.xfail(strict=True, reason="вложенные архивы ищутся только в корне DOCS_DIR, не в подпапках")
def test_nested_zip_in_subfolder_is_extracted(empty_docs_dir, tmp_path):
    inner = make_zip(tmp_path / "inner.zip", {"глубоко.txt": "1"})
    outer = make_zip(empty_docs_dir / "outer.zip", {"папка/inner.zip": inner.read_bytes()})

    main.extract_archive(str(outer), str(empty_docs_dir))

    assert list_files(empty_docs_dir) == ["папка/глубоко.txt"]


# ------------------------------------------------------------
# Негативные сценарии и безопасность
# ------------------------------------------------------------
def test_broken_archive_does_not_crash(empty_docs_dir):
    broken = empty_docs_dir / "broken.zip"
    broken.write_bytes(b"this is not a zip")

    assert main.extract_archive(str(broken), str(empty_docs_dir)) == 0


def test_zip_slip_is_blocked(empty_docs_dir):
    # Zip Slip: имя "../evil.txt" внутри архива пытается выйти из папки распаковки.
    archive = make_zip(empty_docs_dir / "evil.zip", {"../evil.txt": "pwned"})

    main.extract_archive(str(archive), str(empty_docs_dir))

    assert not (empty_docs_dir.parent / "evil.txt").exists()


@pytest.mark.xfail(
    sys.version_info < (3, 14), strict=True,
    reason="tarfile.extractall без filter='data' уязвим к path traversal (безопасно по умолчанию только с Python 3.14)",
)
def test_tar_path_traversal_is_blocked(empty_docs_dir):
    archive = make_tar(empty_docs_dir / "evil.tar.gz", {"../evil.txt": "pwned"})

    main.extract_archive(str(archive), str(empty_docs_dir))

    assert not (empty_docs_dir.parent / "evil.txt").exists()


# TODO:
#  * архив-«бомба» (вложенность глубже 3 уровней) — распаковка должна остановиться;
#  * архив с одинаковыми именами файлов — что перезапишется?
#  * файл с расширением .zip, который на самом деле .txt — не потеряем ли его?
