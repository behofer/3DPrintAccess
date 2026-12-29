"""Build the Windows program: python packaging/build.py  ->  dist/3DPrintAccess-<version>-windows-<arch>.zip"""
import hashlib
import importlib.metadata as metadata
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
NAME = "3DPrintAccess"
sys.path.insert(0, str(ROOT / "src"))
from printaccess import __version__  # noqa: E402


def bundled_packages():
    """Our dependencies and theirs."""
    found, waiting = {}, ["wxPython", "paho-mqtt", "comtypes", "numpy", "keyring", "pyinstaller"]
    while waiting:
        name = waiting.pop()
        key = re.sub(r"[-_.]+", "-", name).lower()
        if key in found:
            continue
        try:
            found[key] = package = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            continue   # not needed on Windows
        if key != "pyinstaller":   # only its start program ends up in the result
            waiting += [re.match(r"[\w.-]+", line).group() for line in package.requires or () if "extra ==" not in line]
    return found


def license_texts():
    parts = [f"{NAME} contains the following software. Thank you to everybody who made it.\n"]
    python_license = Path(sys.base_prefix) / "LICENSE.txt"
    parts.append(f"{'=' * 70}\nPython {sys.version.split()[0]}\n\n{python_license.read_text(encoding='utf-8')}")
    for _key, package in sorted(bundled_packages().items()):
        info = package.metadata
        parts.append(f"{'=' * 70}\n{info['Name']} {package.version}\n"
                     f"License: {info.get('License-Expression') or info.get('License') or 'see text'}\n")
        texts = [file for file in package.files or ()
                 if re.match(r"licen[cs]e|copying|notice|copyright|edl-v|epl-v", file.name, re.I)
                 and not file.suffix.startswith(".py")]
        if not texts:
            print("no license text found for", info["Name"])
        parts += [file.locate().read_text(encoding="utf-8", errors="replace") for file in texts]
    return "\n".join(parts)


def main():
    work, dist = ROOT / "build", ROOT / "dist"
    folder = dist / NAME
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--name", NAME,
                    "--distpath", dist, "--workpath", work, "--specpath", work, "--paths", ROOT / "src",
                    "--collect-data", "printaccess", "--copy-metadata", "keyring",
                    "--hidden-import", "keyring.backends.Windows",
                    "--collect-submodules", "comtypes.gen", ROOT / "packaging" / "launch.py"], check=True)

    result = work / "self-test.txt"
    result.unlink(missing_ok=True)
    code = subprocess.run([folder / f"{NAME}.exe", "--self-test", result], timeout=60).returncode
    print("self test:", result.read_text(encoding="utf-8") if result.exists() else "no result")
    if code:
        sys.exit("The built program does not work.")

    # .txt opens with a double click on every Windows
    shutil.copyfile(ROOT / "README.md", folder / "README.txt")
    shutil.copyfile(ROOT / "LICENSE.md", folder / "LICENSE.txt")
    (folder / "THIRD-PARTY-LICENSES.txt").write_text(license_texts(), encoding="utf-8")
    bits = "x64" if sys.maxsize > 2**32 else "x86"
    archive = Path(shutil.make_archive(dist / f"{NAME}-{__version__}-windows-{bits}", "zip", dist, NAME))
    checksum = hashlib.sha256(archive.read_bytes()).hexdigest()
    archive.with_suffix(".zip.sha256").write_text(f"{checksum}  {archive.name}\n", encoding="utf-8", newline="\n")
    print(archive.name, round(archive.stat().st_size / 1e6, 1), "MB", checksum)


if __name__ == "__main__":
    main()
