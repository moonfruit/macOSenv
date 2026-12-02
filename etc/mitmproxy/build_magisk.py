"""One-shot addon run by the wrapper with mitmdump --options."""
from pathlib import Path
from unittest.mock import patch

from cryptography import x509
from mitmproxy import ctx
from mitmproxy.certs import DEFAULT_DHPARAM
from mitmproxy.utils import magisk


def load(loader):
    directory = Path(ctx.options.confdir)
    root = x509.load_pem_x509_certificate((directory / "mitmproxy-ca-cert.pem").read_bytes())
    with patch.object(magisk, "get_ca_from_files", return_value=root):
        magisk.write_magisk_module(str(directory / "mitmproxy-magisk-module.zip"))
    (directory / "mitmproxy-dhparam.pem").write_bytes(DEFAULT_DHPARAM)
