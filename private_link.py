"""Opt-in MyDesk Android endpoint on one explicitly selected private IPv4 address."""
from datetime import datetime, timedelta, timezone
from ipaddress import IPv4Address, IPv4Network
import json
from pathlib import Path
import secrets
import socket
import ssl
import tempfile

import psutil
import win32crypt
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization as pem
from cryptography.hazmat.primitives.asymmetric import ec

PORT = 9444
NETWORKS = tuple(map(IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))


def private(ip):
    try:
        addr = IPv4Address(ip)
        return any(addr in net for net in NETWORKS)
    except ValueError:
        return False


def interfaces():
    stats = psutil.net_if_stats()
    return [(name, addr.address)
            for name, addresses in psutil.net_if_addrs().items()
            if name in stats and stats[name].isup
            for addr in addresses if addr.family == socket.AF_INET and private(addr.address)]


def select(path, route):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".new")
    tmp.write_text(json.dumps(route), encoding="utf8")
    tmp.replace(path)


def selected(path):
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf8"))
    if data is None:
        return None
    if not isinstance(data, list) or len(data)!=2 or tuple(data) not in interfaces():
        raise ValueError("上次选择的组网地址不可用，请连接蒲公英后刷新。")
    return tuple(data)


def certificate(ip, path):
    if not private(ip):
        raise ValueError("需要私有 IPv4 地址")
    now = datetime.now(timezone.utc)
    if path.exists():
        raw = win32crypt.CryptUnprotectData(path.read_bytes(), None, None, None, 1)[1]
        key = pem.load_pem_private_key(raw, password=None)
        cert = x509.load_pem_x509_certificate(raw)
    else:
        cert = None
    if (not cert or cert.not_valid_after_utc <= now or
            IPv4Address(ip) not in cert.extensions.get_extension_for_class(
                x509.SubjectAlternativeName).value.get_values_for_type(x509.IPAddress)):
        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "MyDesk")])
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
                .public_key(key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now-timedelta(days=1)).not_valid_after(now+timedelta(days=730))
                .add_extension(x509.SubjectAlternativeName([x509.IPAddress(IPv4Address(ip))]), False)
                .add_extension(x509.BasicConstraints(ca=False, path_length=None), True)
                .add_extension(x509.ExtendedKeyUsage([x509.ExtendedKeyUsageOID.SERVER_AUTH]), False)
                .sign(key, hashes.SHA256()))
        raw = (key.private_bytes(pem.Encoding.PEM, pem.PrivateFormat.PKCS8, pem.NoEncryption())
               + cert.public_bytes(pem.Encoding.PEM))
        path.parent.mkdir(exist_ok=True, parents=True)
        tmp = path.with_suffix(".new")
        tmp.write_bytes(win32crypt.CryptProtectData(raw, None, None, None, None, 1))
        tmp.replace(path)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    password = secrets.token_hex(32).encode()
    with tempfile.TemporaryDirectory() as folder:
        bundle = Path(folder)/"tls.pem"
        bundle.write_bytes(cert.public_bytes(pem.Encoding.PEM) + key.private_bytes(
            pem.Encoding.PEM, pem.PrivateFormat.PKCS8, pem.BestAvailableEncryption(password)))
        ctx.load_cert_chain(bundle, password=password)
    return ctx, cert.fingerprint(hashes.SHA256()).hex()


class Link:
    def __init__(self, route, folder):
        if route not in interfaces():
            raise ValueError("请选择蒲公英当前的虚拟 IP")
        self.route = route
        self.ip = route[1]
        self.host = f"{self.ip}:{PORT}"
        self.context, self.pin = certificate(self.ip, folder/"private-tls.dpapi")
        self.address = self.host+"@"+self.pin
