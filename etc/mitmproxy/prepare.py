"""Refresh the Caddy-backed mitmproxy profile under a per-profile lock."""
import fcntl
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def run(*args, data=None):
    return subprocess.run(args, input=data, stdout=subprocess.PIPE, check=True).stdout


def refresh(profile, pki, mitmdump):
    root = (pki / "root.crt").read_bytes()
    intermediate = (pki / "intermediate.crt").read_bytes()
    key = (pki / "intermediate.key").read_bytes()
    bundle = key + intermediate + root

    def matches(name, data):
        file = profile / name
        return file.is_file() and file.read_bytes() == data

    signer = "mitmproxy-ca.pem"
    public = "mitmproxy-ca-cert.pem"
    archive = "mitmproxy-magisk-module.zip"
    # The marker also migrates profiles with a previously cached intermediate-only ZIP.
    marker = ".magisk-root-v1"
    cer = "mitmproxy-ca-cert.cer"
    p12 = "mitmproxy-ca-cert.p12"
    downloads = [public, cer, p12, archive, "mitmproxy-dhparam.pem"]
    update_downloads = not (matches(marker, root) and all((profile / n).is_file() for n in downloads))
    update_signer = not matches(signer, bundle)
    links = {}
    for name in ("config.yaml", "config.yml"):
        link = profile / name
        target = profile.parent / name
        if not link.is_symlink() or link.readlink() != target:
            links[name] = target
    if not (update_signer or update_downloads or links):
        run("openssl", "verify", "-CAfile", profile / public, data=intermediate)
        return
    with TemporaryDirectory(dir=profile) as temp:
        stage = Path(temp)
        if update_signer:
            if run("openssl", "pkey", "-pubout", data=key) != run("openssl", "x509", "-pubkey", "-noout", data=intermediate):
                raise ValueError("Caddy intermediate certificate and private key do not match")
            (stage / public).write_bytes(root)
            run("openssl", "verify", "-CAfile", stage / public, data=intermediate)
            (stage / signer).write_bytes(bundle)
        else:
            run("openssl", "verify", "-CAfile", pki / "root.crt", data=intermediate)

        if update_downloads:
            (stage / public).write_bytes(root)
            (stage / cer).write_bytes(root)
            run("openssl", "pkcs12", "-export", "-nokeys", "-in", stage / public,
                "-passout", "pass:", "-out", stage / p12)
            run(mitmdump, "--set", f"confdir={stage}", "-s", Path(__file__).with_name("build_magisk.py"), "--options")
            if not (stage / archive).is_file():
                raise RuntimeError("mitmdump did not generate the Magisk module")
            for name in downloads:
                (stage / name).replace(profile / name)
            (stage / marker).write_bytes(root)
            (stage / marker).replace(profile / marker)
        if update_signer:
            (stage / signer).replace(profile / signer)
        for name, target in links.items():
            (stage / name).symlink_to(target)
            (stage / name).replace(profile / name)


if __name__ == "__main__":
    profile, pki, mitmdump = map(Path, sys.argv[1:])
    profile.mkdir(parents=True, exist_ok=True)
    with (profile / ".prepare.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        refresh(profile, pki, mitmdump)
