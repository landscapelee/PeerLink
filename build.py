"""Build the x64 WinForms client from a verified WebView2 NuGet package."""
import argparse
import hashlib
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parent
SDK_VERSION = "1.0.4402.50"
DIGEST = "ce932a5fc2e49a050839434eec3d31f8ff0b7cb8e2ffcc79cb541b256f4b1f2b"
NUGET = (f"https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/{SDK_VERSION}/"
         f"microsoft.web.webview2.{SDK_VERSION}.nupkg")
FILES = {
    "lib/net462/Microsoft.Web.WebView2.Core.dll": "Microsoft.Web.WebView2.Core.dll",
    "lib/net462/Microsoft.Web.WebView2.WinForms.dll": "Microsoft.Web.WebView2.WinForms.dll",
    "runtimes/win-x64/native/WebView2Loader.dll": "WebView2Loader.dll",
    "LICENSE.txt": "WebView2-LICENSE.txt",
    "NOTICE.txt": "WebView2-NOTICE.txt",
}


def restore(package):
    if package:
        data = package.read_bytes()
    else:
        print(f"Downloading Microsoft.Web.WebView2 {SDK_VERSION} from NuGet...", flush=True)
        with urllib.request.urlopen(NUGET, timeout=90) as response:
            data = response.read(64 * 1024 * 1024)
    if hashlib.sha256(data).hexdigest() != DIGEST:
        raise SystemExit("Unexpected WebView2 package hash. No files were extracted.")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for key, name in FILES.items():
            with archive.open(key) as src, (ROOT / name).open("wb") as dst:
                shutil.copyfileobj(src, dst)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sdk", type=Path, help="Use an existing WebView2 .nupkg for offline builds")
    args = parser.parse_args()
    if sys.version_info < (3, 11) or os.name != "nt":
        raise SystemExit("Use Python 3.11+ on Windows x64.")
    compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    if not compiler.is_file():
        raise SystemExit("The .NET Framework 4.x C# compiler was not found.")
    restore(args.sdk)
    subprocess.run([
        str(compiler), "/nologo", "/codepage:65001", "/target:winexe", "/platform:x64",
        "/win32icon:peerlink.ico", "/win32manifest:app.manifest", "/out:PeerLink.exe",
        "/reference:System.Windows.Forms.dll", "/reference:System.Drawing.dll",
        "/reference:Microsoft.Web.WebView2.Core.dll",
        "/reference:Microsoft.Web.WebView2.WinForms.dll", "PeerWindow.cs",
    ], cwd=ROOT, check=True)
    print("Built PeerLink.exe. Keep the Python, HTML and WebView2 files beside it.")


if __name__ == "__main__":
    main()
