"""Bound anonymous file delivery with independent stage, execute and discard actions."""
import hashlib
import http.client
import os
from pathlib import Path
import re
import ssl
import stat
import subprocess
import sys
from urllib.parse import urlsplit

SIZE = 2207
DIGEST = "17886c94c49d7158380c359004e186e4eef245dab2dfd08f287b14c83c7de80b"
HOST_KEY = "SHA256:hrd7FErTiLjMyTBERviNDBgIVdoZCfaT7nNSeH2viBE"
DIRECTORY = Path("/root/wb52-center01-base-5367e5e")
FILE = DIRECTORY / "BASE-PULL.txt"


def approved_path(url):
    match = re.fullmatch(
        r"https://raw\.githubusercontent\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/[a-f0-9]{40}/BASE-PULL.txt",
        url,
    )
    if not match or any(part in (".", "..") for part in urlsplit(url).path.split("/")):
        raise ValueError("SOURCE")
    return urlsplit(url).path


def verify(raw):
    actual = hashlib.sha256(raw).hexdigest()
    print("CENTER01_FILE_ACTUAL_SHA256=" + actual, flush=True)
    if len(raw) != SIZE:
        raise ValueError("SIZE")
    if actual != DIGEST:
        raise ValueError("DIGEST")
    return raw


def fetch(url):
    path = approved_path(url)
    context = ssl.create_default_context()
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    conn = http.client.HTTPSConnection("raw.githubusercontent.com", timeout=8, context=context)
    try:
        conn.request("GET", path, headers={"Accept-Encoding": "identity"})
        with conn.getresponse() as response:
            if response.status != 200:
                raise ValueError("HTTP")
            if response.getheader("Content-Encoding") not in (None, "identity"):
                raise ValueError("ENCODING")
            return verify(response.read(SIZE + 1))
    finally:
        conn.close()


def stage(url):
    # Fetch and verify in bounded memory before touching the filesystem.
    raw = fetch(url)
    DIRECTORY.mkdir(mode=0o700)
    try:
        with FILE.open("xb") as output:
            output.write(raw)
            output.flush()
            os.fsync(output.fileno())
            os.fchmod(output.fileno(), 0o400)
    except BaseException:
        FILE.unlink(missing_ok=True)
        DIRECTORY.rmdir()
        raise
    print("CENTER01_FILE_STAGE=PASS")


def staged_bytes():
    directory = DIRECTORY.lstat()
    if (not stat.S_ISDIR(directory.st_mode) or directory.st_uid != 0
            or stat.S_IMODE(directory.st_mode) != 0o700):
        raise ValueError("DIRECTORY")
    fd = os.open(FILE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as source:
        info = os.fstat(source.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_nlink != 1
                or stat.S_IMODE(info.st_mode) != 0o400):
            raise ValueError("FILE")
        return verify(source.read(SIZE + 1))


def main(action, url):
    try:
        if os.geteuid() != 0:
            raise ValueError("NOT_ROOT")
        result = subprocess.check_output(
            ["/usr/bin/ssh-keygen", "-lf", "/etc/ssh/ssh_host_ed25519_key.pub", "-E", "sha256"],
            stderr=subprocess.DEVNULL, timeout=5, text=True,
        ).split()
        if len(result) < 2 or result[1] != HOST_KEY:
            raise ValueError("HOST_PIN")
        if action == "stage":
            stage(url)
        elif action == "run":
            # Bash reads the exact verified snapshot, not a reopened filename.
            return subprocess.run(["/bin/bash", "-c", staged_bytes().decode("ascii")],
                                  stdin=subprocess.DEVNULL).returncode
        elif action == "discard":
            staged_bytes()
            FILE.unlink()
            DIRECTORY.rmdir()
            print("CENTER01_FILE_DISCARD=PASS")
        else:
            raise ValueError("ACTION")
    except ValueError as error:
        code = str(error)
        print("CENTER01_FILE_STOP=" + (code if re.fullmatch("[A-Z_]+", code) else "INVALID"))
        return 1
    except (OSError, subprocess.SubprocessError, http.client.HTTPException):
        print("CENTER01_FILE_STOP=IO")
        return 1
    return 0

sys.exit(main("stage", approved_artifact_url.rsplit("/", 1)[0] + "/BASE-PULL.txt"))
