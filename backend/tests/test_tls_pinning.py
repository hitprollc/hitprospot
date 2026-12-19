"""Épinglage du certificat RouterOS : vrai serveur TLS local avec certificat auto-signé."""
import datetime as dt
import http.server
import json
import ssl
import tempfile
import threading

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from app.mikrotik.base import RouterError
from app.mikrotik.routeros import RouterOSDriver, fetch_peer_certificate


def self_signed():
    """Certificat comparable à celui créé par le script de provisionnement (CN=hps-api, tls-server)."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "hps-api")])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(days=1))
            .not_valid_after(now + dt.timedelta(days=3650))
            .add_extension(x509.KeyUsage(True, True, False, False, False, False, False, False, False), critical=False)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .sign(key, hashes.SHA256()))
    d = tempfile.mkdtemp()
    cf, kf = f"{d}/c.pem", f"{d}/k.pem"
    open(cf, "wb").write(cert.public_bytes(serialization.Encoding.PEM))
    open(kf, "wb").write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                           serialization.NoEncryption()))
    return cf, kf


class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({"version": "7.20", "name": "R1"}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


@pytest.fixture()
def tls_server():
    cf, kf = self_signed()
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cf, kf)
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.server_address[1]
    srv.shutdown()


def test_pinned_certificate_accepted_other_rejected(tls_server):
    pem, fp = fetch_peer_certificate("127.0.0.1", tls_server)
    assert len(fp) == 64 and "BEGIN CERTIFICATE" in pem
    d = RouterOSDriver("127.0.0.1", tls_server, "u", "p", pinned_pem=pem, timeout=5)
    assert d.system_info()["version"] == "7.20"
    d.close()
    other_pem = open(self_signed()[0]).read()  # un autre certificat (interception / routeur remplacé)
    d2 = RouterOSDriver("127.0.0.1", tls_server, "u", "p", pinned_pem=other_pem, timeout=5)
    with pytest.raises(RouterError, match="épinglé"):
        d2.system_info()


def test_unpinned_tls_refused():
    with pytest.raises(RouterError):
        RouterOSDriver("127.0.0.1", 443, "u", "p")
