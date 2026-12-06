"""Smoke-test the OS launcher in an extracted public download with a fresh profile."""
import http.cookiejar
import json
import os
import platform
import re
import signal
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path


def test_download(archive):
    with tempfile.TemporaryDirectory() as folder:
        sandbox = Path(folder)
        with zipfile.ZipFile(archive) as bundle:
            bundle.extractall(sandbox)
            for info in bundle.infolist():
                item = sandbox / info.filename
                if os.name != "nt" and info.external_attr >> 16 & 0o111:
                    item.chmod(0o755)
        kit = sandbox / "Dashboard"
        system = platform.system()
        if system == "Windows":
            # CALL keeps the quoted batch filename intact when /c receives extra options.
            command = ["cmd.exe", "/d", "/c", "call", "Open Dashboard.cmd"]
        elif system == "Darwin":
            command = ["./Open Dashboard.command"]
        else:
            command = ["./Open Dashboard.sh"]
        home = sandbox / "profile"
        home.mkdir()
        environ = dict(os.environ, HOME=str(home), USERPROFILE=str(home), APPDATA=str(home),
                       LOCALAPPDATA=str(home), XDG_CONFIG_HOME=str(home), XDG_DATA_HOME=str(home),
                       DASHBOARD_ADB=sys.executable, DASHBOARD_PYTHON=sys.executable)
        with (sandbox / "start.log").open("w+") as log:
            process = subprocess.Popen(command + ["--port", "0", "--no-browser"], cwd=kit,
                                       env=environ, stdout=log, stderr=subprocess.STDOUT,
                                       start_new_session=os.name != "nt")
            try:
                deadline = time.monotonic() + 60
                while time.monotonic() < deadline:
                    output = (sandbox / "start.log").read_text(errors="replace")
                    link = re.search(r"http://127\.0\.0\.1:\d+/bootstrap/[A-Za-z0-9_-]+", output)
                    if link:
                        break
                    if process.poll() is not None:
                        raise RuntimeError("Launcher exited before opening Dashboard: " + output)
                    time.sleep(0.1)
                else:
                    if system == "Darwin":
                        trace = sandbox / "startup-stack.txt"
                        try:
                            subprocess.run(["/usr/bin/sample", str(process.pid), "1", "10", "-file", str(trace)],
                                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
                            sample = trace.read_text(errors="replace").partition("Call graph:")[2]
                            output += "\nStartup stack:\n" + "\n".join(sample.splitlines()[:25])
                        except (OSError, subprocess.TimeoutExpired):
                            pass
                    raise RuntimeError("Launcher did not print a sign-in URL within 60 seconds: " + output)
                client = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
                with client.open(link[0], timeout=5) as page:
                    assert "<title>Home layout · Dashboard</title>" in page.read().decode("utf-8")
                    origin = page.geturl()
                with client.open(origin + "api/state", timeout=5) as reply:
                    state = json.load(reply)
                    assert state["role"] == "mac" and not state["tv"]["connected"]
            finally:
                if process.poll() is None:
                    if os.name == "nt":
                        subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True)
                    else:
                        os.killpg(process.pid, signal.SIGTERM)
                process.wait(timeout=10)
        print("Extracted Dashboard opened an authorized owner session on " + system)


if __name__ == "__main__":
    test_download(sys.argv[1])
