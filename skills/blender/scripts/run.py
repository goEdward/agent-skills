"""Launch a reviewed bpy script in a fresh Blender background process."""
import os
from pathlib import Path
import shutil
import subprocess
import sys


def executable():
    config = Path.home() / ".config/agent-secrets/blender.env"
    override = os.getenv("BLENDER_BIN")
    if not override and config.is_file():
        for line in config.read_text(encoding="utf-8-sig").splitlines():
            key, _, value = line.partition("=")
            if key.strip() == "BLENDER_BIN":
                override = value.strip().strip('"')
    if override:
        return str(Path(override).expanduser())
    found = shutil.which("blender")
    if found:
        return found
    if sys.platform == "darwin":
        for root in (Path("/Applications"), Path.home() / "Applications"):
            app = root / "Blender.app/Contents/MacOS/Blender"
            if app.is_file():
                return str(app)
    if os.name == "nt":
        root = Path(os.environ["ProgramFiles"]) / "Blender Foundation"
        for app in sorted(root.glob("Blender */blender.exe"), reverse=True):
            return str(app)
    sys.exit("Blender unavailable. Set BLENDER_BIN to the executable.")


if __name__ == "__main__":
    if len(sys.argv) < 2 or not Path(sys.argv[1]).is_file():
        sys.exit("Usage: run.py scene.py [arguments]")
    command = [executable(), "--background", "--factory-startup", "--disable-autoexec",
               "--python-exit-code", "1", "--python", str(Path(sys.argv[1]).resolve()),
               "--", *sys.argv[2:]]
    sys.exit(subprocess.call(command))
