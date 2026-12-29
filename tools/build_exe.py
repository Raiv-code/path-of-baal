"""Builds "Path of Ba'al.exe" and the runtime folder it needs. Run with MSYS2's UCRT64 Python: python tools/build_exe.py [folder]

folder: a "ucrt64" folder to take the runtime from, such as freshly unpacked packages. Its Python must be the one running this.

Only needed again after changing the icon or launcher.c: the exe runs main.py and app/ as they are.
"""
import os
import py_compile
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
GCC = Path(sys.argv[2] if len(sys.argv) > 2 else sys.base_prefix) / "bin"
MSYS = Path(sys.argv[1] if len(sys.argv) > 1 else sys.base_prefix)
VERSION = "%d.%d" % sys.version_info[:2]
DLL, PACK = "libpython%s.dll" % VERSION, "python%s.zip" % VERSION.replace(".", "")
LIB = MSYS / "lib/python{}".format(VERSION)
EXE, RUNTIME = APP / "Path of Ba'al.exe", APP / "runtime"
SKIP = {"test", "idlelib", "lib2to3", "ensurepip", "turtledemo", "site-packages", "lib-dynload", "__pycache__", "venv", "pydoc_data",
        # servers, mail, databases and debuggers the overlay never uses
        "sqlite3", "xmlrpc", "wsgiref", "smtplib.py", "imaplib.py", "poplib.py", "ftplib.py", "telnetlib.py", "nntplib.py",
        "mailbox.py", "cgi.py", "cgitb.py", "pydoc.py", "pdb.py", "bdb.py", "doctest.py", "unittest", "_aix_support.py"}
SKIP_MODULES = ("_remote_debugging", "pyexpat", "_elementtree", "_bz2", "_lzma", "_zstd", "_ctypes_test", "_test", "_xx", "xx", "_curses", "_dbm", "_gdbm", "readline", "_sqlite")
ENV = dict(os.environ, PATH=str(GCC) + os.pathsep + os.environ["PATH"])


def writable(path):
    """The licence and Tcl files come read-only, which would block the next build."""
    for file in path.rglob("*"):
        file.chmod(0o666)


def needed(files):
    """Every MSYS2 DLL the files load, directly or not."""
    found, todo = {}, list(files)
    while todo:
        out = subprocess.run(["objdump", "-p", str(todo.pop())], capture_output=True, text=True, check=True, env=ENV).stdout
        for line in out.splitlines():
            if "DLL Name:" in line:
                name = line.split()[-1]
                path = MSYS / "bin" / name
                if name.lower() not in found and path.is_file():
                    found[name.lower()] = path
                    todo.append(path)
    return list(found.values())


def build(work):
    fresh = work / "runtime"
    fresh.mkdir()
    modules = [p for p in (LIB / "lib-dynload").glob("*.pyd") if not p.name.startswith(SKIP_MODULES)]
    python = MSYS / "bin" / DLL
    for path in [python, *modules, *needed([python, *modules])]:
        shutil.copy2(path, fresh / path.name)
    with zipfile.ZipFile(fresh / PACK, "w", zipfile.ZIP_DEFLATED) as pack:
        for path in sorted(LIB.rglob("*.py")):
            part = path.relative_to(LIB)
            if not SKIP & set(part.parts) and not part.parts[0].startswith("config-"):
                done = py_compile.compile(str(path), str(work / "one.pyc"), dfile=part.as_posix(), doraise=True)
                pack.write(done, part.with_suffix(".pyc").as_posix())
    for name in ("tcl8.6", "tk8.6"):
        shutil.copytree(MSYS / "lib" / name, fresh / name, ignore=shutil.ignore_patterns("demos", "tzdata", "*.sh", "*.a"))
    certs = fresh / "etc/ssl/certs"
    certs.mkdir(parents=True)
    bundles = [MSYS / "etc/ssl/certs/ca-bundle.crt", MSYS.parent / "usr/ssl/certs/ca-bundle.crt"]
    shutil.copy2(next(b for b in bundles if b.is_file() and b.stat().st_size), certs)
    licences = fresh / "licenses"
    for name in ("python" + VERSION, "python", "openssl", "tcl", "tk", "zlib", "libffi", "mpdecimal", "gcc-libs", "libgcc", "libwinpthread"):
        source = MSYS / "share/licenses" / name
        if source.is_dir():
            shutil.copytree(source, licences / name)
    shutil.copy2(MSYS / "lib/tk8.6/demos/license.terms", licences / "tcl-tk.txt")      # one text for both

    shutil.copy2(APP / "app/icon.ico", work / "icon.ico")
    (work / "app.rc").write_text("""1 ICON "icon.ico"
1 VERSIONINFO
FILEVERSION 1,0,0,0
BEGIN
 BLOCK "StringFileInfo" BEGIN BLOCK "040904b0" BEGIN
  VALUE "FileDescription", "Path of Ba'al"
  VALUE "ProductName", "Path of Ba'al"
  VALUE "FileVersion", "1.0"
 END END
 BLOCK "VarFileInfo" BEGIN VALUE "Translation", 0x409, 1200 END
END
""", "ascii")
    shutil.copy2(APP / "tools/launcher.c", work)
    run = lambda *command: subprocess.run(command, cwd=work, check=True, env=ENV)
    run("windres", "app.rc", "-O", "coff", "-o", "app.res")
    run("gcc", "-O2", "-Wall", "-municode", "-mwindows", "-static-libgcc",
        '-DPY_DLL=L"runtime\\\\%s"' % DLL, '-DPY_ZIP=L"runtime\\\\%s"' % PACK, "launcher.c", "app.res",
        "-I" + str(MSYS / "include" / ("python" + VERSION)), "-o", "overlay.exe")
    writable(fresh)
    if RUNTIME.exists():
        writable(RUNTIME)
        shutil.rmtree(RUNTIME)
    shutil.copytree(fresh, RUNTIME)
    shutil.copy2(work / "overlay.exe", EXE)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        build(Path(folder))
    size = sum(p.stat().st_size for p in RUNTIME.rglob("*") if p.is_file())
    print(f"{EXE.name}: {EXE.stat().st_size // 1024} KB, runtime: {size / 1e6:.0f} MB in {sum(1 for _ in RUNTIME.rglob('*'))} files")
