"""Let Yahoo's curl client use the PC's trusted CAs without disabling TLS."""
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import os
import ssl
import tempfile
import certifi
from curl_cffi import requests


@lru_cache(maxsize=1)
def ca_bundle():
    if not hasattr(ssl, 'enum_certificates'):
        return certifi.where()
    certificates = set()
    for store in ('ROOT', 'CA'):
        for certificate, encoding, trust in ssl.enum_certificates(store):
            if encoding == 'x509_asn' and (trust is True or '1.3.6.1.5.5.7.3.1' in trust):
                certificates.add(certificate)
    content = Path(certifi.where()).read_text(encoding='ascii') + '\n'
    content += '\n'.join(ssl.DER_cert_to_PEM_cert(cert) for cert in sorted(certificates))
    root = Path(os.getenv('FINANCIAL_DATA_DIR') or Path(__file__).parent / 'data') / 'network'
    root.mkdir(parents=True, exist_ok=True)
    path = root / ('trusted-ca-' + sha256(content.encode('ascii')).hexdigest()[:16] + '.pem')
    if not path.exists():
        fd, temporary = tempfile.mkstemp(dir=root, suffix='.pem')
        try:
            with os.fdopen(fd, 'w', encoding='ascii') as stream:
                stream.write(content)
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
    return str(path.resolve())


def yahoo_session():
    return requests.Session(impersonate='chrome', verify=ca_bundle())
