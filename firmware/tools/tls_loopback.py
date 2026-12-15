"""Isolated host TLS reference, not an ESP32 emulator. Run from firmware."""
import argparse
import json
import os
import secrets
import socket
import ssl
import subprocess
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

OPENSSL = Path("D:/Git/usr/bin/openssl.exe")
BROKER = Path("D:/Tools/mosquitto")
HOST = "broker.test"
NOW = datetime.now(timezone.utc)


def stamp(hours):
    return (NOW + timedelta(hours=hours)).strftime("%Y%m%d%H%M%SZ")


def run(*args):
    subprocess.run(args, check=True, capture_output=True)


def generate():
    for name in ("ca", "other", "leaf"):
        args = ["-new", "-newkey", "rsa:2048", "-nodes", "-keyout", name + ".key",
                "-subj", "/CN=" + name, "-out", name + ".pem"]
        if name != "leaf":
            args.extend(["-x509", "-days", "2", "-addext", "basicConstraints=critical,CA:TRUE"])
        run(OPENSSL, "req", *args)
    for name, start, end, usage in (("valid", -1, 1, "serverAuth"), ("expired", -2, -1, "serverAuth"),
                                    ("future", 1, 2, "serverAuth"), ("client", -1, 1, "clientAuth")):
        Path("ext").write_text("basicConstraints=CA:FALSE\nsubjectAltName=DNS:" + HOST +
                               "\nextendedKeyUsage=" + usage + "\n")
        run(OPENSSL, "x509", "-req", "-in", "leaf.pem", "-CA", "ca.pem", "-CAkey", "ca.key",
            "-not_before", stamp(start), "-not_after", stamp(end), "-extfile", "ext", "-out", name + ".crt")


def field(value):
    return len(value).to_bytes(2, "big") + value


def check(port, password, host=HOST, ca="ca.pem", error=None, refused=False):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.load_verify_locations(ca)
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=3) as sock:
            with ctx.wrap_socket(sock, server_hostname=host) as tls:
                if error:
                    raise AssertionError("unexpected TLS acceptance")
                data = b"\0\4MQTT\4\xc2\0\x05" + field(b"probe") + field(b"esp32") + field(password)
                tls.sendall(b"\x10" + bytes([len(data)]) + data)
                with tls.makefile("rb") as stream:
                    result = stream.read(4)
                if result != (b"\x20\2\0\5" if refused else b"\x20\2\0\0"):
                    raise AssertionError(result)
    except ssl.SSLCertVerificationError as exc:
        if exc.verify_code != error:
            raise
    print("PASS", host, ca, error or ("credentials refused" if refused else "accepted"))


def synthetic_header(target):
    # Never overwrite or read an operator's header. The test CA key dies with the temp directory.
    target.parent.mkdir(exist_ok=True)
    with target.open("x") as out:
        for name, value in {
            "HOST": "synthetic.invalid.cloudapp.azure.com",
            "SSID": "synthetic",
            "WIFI_PASSWORD": secrets.token_hex(16),
            "MQTT_PASSWORD": secrets.token_hex(24),
            "CA": Path("ca.pem").read_text(),
        }.items():
            print("#define PRODUCTION_" + name, json.dumps(value), file=out)


def exercise():
    password = secrets.token_hex(20)
    Path("users").write_text("esp32:" + password + "\n")
    run(BROKER / "mosquitto_passwd.exe", "-U", "users")
    for cert, code in (("valid", None), ("expired", 10), ("future", 9), ("client", 26)):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        if port == 8883:
            raise RuntimeError("reserved port")
        Path("local.conf").write_text(
            f"listener {port} 127.0.0.1\nallow_anonymous false\npassword_file users\n"
            f"certfile {cert}.crt\nkeyfile leaf.key\n")
        proc = subprocess.Popen([BROKER / "mosquitto.exe", "-c", "local.conf"], stderr=subprocess.DEVNULL)
        try:
            for _ in range(100):
                if proc.poll() is not None:
                    raise RuntimeError("isolated broker failed")
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=.2):
                        break
                except OSError:
                    time.sleep(.05)
            check(port, password.encode(), error=code)
            if not code:
                check(port, password.encode(), host="wrong.test", error=62)
                check(port, password.encode(), ca="other.pem", error=20)
                check(port, b"wrong", refused=True)
                Path("bad.pem").write_text("invalid")
                for file, expected in (("bad.pem", ssl.SSLError), ("absent.pem", FileNotFoundError)):
                    try:
                        check(port, b"", ca=file)
                    except expected:
                        print("PASS rejected", file)
                    else:
                        raise AssertionError(file)
        finally:
            proc.terminate()
            proc.wait(timeout=5)


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[2] / ".tmp"
    if root.drive.upper() != "D:":
        raise RuntimeError("D: required")
    parser = argparse.ArgumentParser()
    parser.add_argument("--synthetic-header", action="store_true")
    options = parser.parse_args()
    old = Path.cwd()
    with tempfile.TemporaryDirectory(dir=root) as work:
        try:
            os.chdir(work)
            generate()
            exercise()
            if options.synthetic_header:
                synthetic_header(root.parent / "firmware/.provision/secrets.h")
        finally:
            os.chdir(old)
