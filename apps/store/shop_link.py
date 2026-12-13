"""The address customers' phones use to open the Shop, for the QR code.

The admin usually opens the system on the server PC itself (127.0.0.1), and
a phone can't reach that address. So unless the Administrator saved an
address in Shop QR Code, use this computer's own network address and the
port the server answers on.
"""

import ipaddress
import socket

from .models import StoreSettings


def _usable(ip):
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return addr.version == 4 and not (addr.is_loopback or addr.is_link_local or addr.is_unspecified)


def local_ips():
    """This computer's IPv4 network addresses, main one first. Nothing is
    sent: connecting a UDP socket only asks the system which address it would
    use."""
    found = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            found.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        found += socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        pass
    result = []
    for ip in found:
        if _usable(ip) and ip not in result:
            result.append(ip)
    return result


def _port(request):
    """":8000"-style suffix: the port the browser used, else the server's."""
    host = request.get_host()
    port = host.rsplit(":", 1)[1] if ":" in host and not host.endswith("]") else request.get_port()
    default = "443" if request.is_secure() else "80"
    return "" if str(port) == default else f":{port}"


def _host_is_loopback(request):
    host = request.get_host().rsplit(":", 1)[0].strip("[]")
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def detected_urls(request):
    """Shop addresses that should work from other devices on the network."""
    urls = []
    if not _host_is_loopback(request):
        urls.append(request.build_absolute_uri("/"))
    scheme = request.scheme
    port = _port(request)
    for ip in local_ips():
        url = f"{scheme}://{ip}{port}/"
        if url not in urls:
            urls.append(url)
    return urls


def shop_url(request, settings_obj=None):
    """The address the Shop QR code opens."""
    settings_obj = settings_obj or StoreSettings.load()
    if settings_obj.shop_public_url:
        return settings_obj.shop_public_url
    urls = detected_urls(request)
    return urls[0] if urls else request.build_absolute_uri("/")
