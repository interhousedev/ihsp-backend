"""LMS-RUNTIME: archives of a runtime extract safely, nothing leaves the directory."""

import io
import tarfile
import zipfile
from pathlib import Path

from app.modules.lms.infrastructure import runtime_archive
from app.modules.lms.infrastructure.runtime_archive import extract_archive, unpack
from app.modules.lms.ports.runtime_assets import RuntimeFetchError

import pytest


def _zip(
    path: Path, files: dict[str, bytes], links: dict[str, str] | None = None
) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
        for name, target in (links or {}).items():
            info = zipfile.ZipInfo(name)
            info.external_attr = 0o120777 << 16
            archive.writestr(info, target)
    return path


def _tar(
    path: Path,
    files: dict[str, bytes],
    links: dict[str, str] | None = None,
    mode: str = "w:gz",
) -> Path:
    with tarfile.open(path, mode) as archive:  # type: ignore[call-overload]
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
        for name, target in (links or {}).items():
            info = tarfile.TarInfo(name)
            info.type = tarfile.SYMTYPE
            info.linkname = target
            archive.addfile(info)
    return path


def _tree(dest: Path) -> dict[str, bytes]:
    return {
        p.relative_to(dest).as_posix(): p.read_bytes()
        for p in dest.rglob("*")
        if p.is_file()
    }


@pytest.mark.parametrize("kind", ["zip", "tgz"])
def test_traversal_and_absolute_members_are_skipped(tmp_path: Path, kind: str) -> None:
    """LMS-RUNTIME: `..` and absolute member names never reach the disk."""
    files = {
        "ok.js": b"1",
        "../evil.js": b"x",
        "a/../../evil2.js": b"x",
        "/abs.js": b"x",
        "sub/ok.wasm": b"2",
    }
    src = tmp_path / ("s.zip" if kind == "zip" else "s.tgz")
    (_zip if kind == "zip" else _tar)(src, files)
    dest = tmp_path / "out"
    dest.mkdir()
    manifest = extract_archive(src, dest)
    assert _tree(dest) == {"ok.js": b"1", "sub/ok.wasm": b"2"}
    assert sorted((m.path, m.size) for m in manifest) == [
        ("ok.js", 1),
        ("sub/ok.wasm", 1),
    ]
    assert not (tmp_path / "evil.js").exists()
    assert not (tmp_path / "evil2.js").exists()


@pytest.mark.parametrize("kind", ["zip", "tgz"])
def test_symlinks_are_skipped(tmp_path: Path, kind: str) -> None:
    """LMS-RUNTIME: a link member is dropped, regular files stay."""
    src = tmp_path / ("s.zip" if kind == "zip" else "s.tgz")
    (_zip if kind == "zip" else _tar)(
        src, {"a.js": b"a", "b.js": b"b"}, links={"link.js": "/etc/passwd"}
    )
    dest = tmp_path / "out"
    dest.mkdir()
    extract_archive(src, dest)
    assert sorted(_tree(dest)) == ["a.js", "b.js"]
    assert not (dest / "link.js").exists()


@pytest.mark.parametrize("kind", ["zip", "tgz"])
def test_a_single_top_level_directory_is_stripped(tmp_path: Path, kind: str) -> None:
    """LMS-RUNTIME: `pyodide/…` becomes `…`; two top-level names keep their paths."""
    src = tmp_path / ("s.zip" if kind == "zip" else "s.tgz")
    (_zip if kind == "zip" else _tar)(
        src, {"pyodide/pyodide.js": b"j", "pyodide/lib/x.wasm": b"w"}
    )
    dest = tmp_path / "out"
    dest.mkdir()
    extract_archive(src, dest)
    assert sorted(_tree(dest)) == ["lib/x.wasm", "pyodide.js"]

    src2 = tmp_path / "two.tgz"
    _tar(src2, {"a/x.js": b"1", "b/y.js": b"2"})
    dest2 = tmp_path / "out2"
    dest2.mkdir()
    extract_archive(src2, dest2)
    assert sorted(_tree(dest2)) == ["a/x.js", "b/y.js"]


def test_a_file_directly_at_the_root_keeps_the_directory(tmp_path: Path) -> None:
    """LMS-RUNTIME: the top directory is stripped only when it holds everything."""
    src = _zip(tmp_path / "s.zip", {"pkg/a.js": b"1", "root.js": b"2"})
    dest = tmp_path / "out"
    dest.mkdir()
    extract_archive(src, dest)
    assert sorted(_tree(dest)) == ["pkg/a.js", "root.js"]


def test_too_many_files_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """LMS-RUNTIME: the file-count cap is exact: N passes, N+1 fails."""
    monkeypatch.setattr(runtime_archive, "MAX_FILES", 3)
    ok = _zip(tmp_path / "ok.zip", {f"f{i}.js": b"x" for i in range(3)})
    dest = tmp_path / "out"
    dest.mkdir()
    assert len(extract_archive(ok, dest)) == 3
    bad = _zip(tmp_path / "bad.zip", {f"f{i}.js": b"x" for i in range(4)})
    with pytest.raises(RuntimeFetchError, match="more than 3 files"):
        extract_archive(bad, tmp_path / "out2")


def test_oversized_extraction_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """LMS-RUNTIME: the extracted-size cap stops a zip bomb."""
    monkeypatch.setattr(runtime_archive, "MAX_EXTRACTED_BYTES", 100)
    ok = _tar(tmp_path / "ok.tgz", {"a.bin": b"x" * 100})
    dest = tmp_path / "out"
    dest.mkdir()
    assert extract_archive(ok, dest)[0].size == 100
    bad = _tar(tmp_path / "bad.tgz", {"a.bin": b"x" * 60, "b.bin": b"x" * 41})
    with pytest.raises(RuntimeFetchError, match="size cap"):
        extract_archive(bad, tmp_path / "out2")
    bomb = _zip(tmp_path / "bomb.zip", {"a.bin": b"\0" * 101})
    with pytest.raises(RuntimeFetchError, match="size cap"):
        extract_archive(bomb, tmp_path / "out3")


def test_garbage_and_empty_archives_are_refused(tmp_path: Path) -> None:
    """LMS-RUNTIME: a non-archive, or an archive with no usable file, fails cleanly."""
    junk = tmp_path / "junk"
    junk.write_bytes(b"this is not an archive")
    with pytest.raises(RuntimeFetchError):
        extract_archive(junk, tmp_path / "o1")
    only_bad = _zip(tmp_path / "bad.zip", {"../x.js": b"x"})
    with pytest.raises(RuntimeFetchError, match="no files"):
        extract_archive(only_bad, tmp_path / "o2")


def test_unpack_places_a_single_file_under_its_name(tmp_path: Path) -> None:
    """LMS-RUNTIME: a plain file keeps its name; a path-like name is refused."""
    src = tmp_path / "source"
    src.write_bytes(b"\0asm")
    dest = tmp_path / "out"
    manifest = unpack(src, dest, "clang.wasm")
    assert [(m.path, m.size) for m in manifest] == [("clang.wasm", 4)]
    assert (dest / "clang.wasm").read_bytes() == b"\0asm"
    with pytest.raises(RuntimeFetchError):
        unpack(src, dest, "..")
    with pytest.raises(RuntimeFetchError):
        unpack(src, dest, "")
