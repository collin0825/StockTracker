"""Where a request really comes from.

nginx tells the address it was called from (X-Real-IP). With Tailscale Serve, or another HTTPS proxy on the same
machine, in front of it that is the address of this machine for everybody, so twenty wrong passwords of one person
would stop everyone from signing in. Such a local proxy names the caller in X-Forwarded-For, but so can anybody
else: the header counts only when the request came through an address listed here.
"""
import ipaddress
from functools import lru_cache
from ..config import settings

# The host itself as seen from a container: Podman machine, and the default network of Docker Desktop.
HOST=('127.0.0.0/8','::1/128','192.168.127.1/32','192.168.65.0/24')
TAILSCALE=tuple(ipaddress.ip_network(x) for x in ('100.64.0.0/10','fd7a:115c:a1e0::/48'))


def address(value):
    """An IP address, or None. ::ffff:1.2.3.4 is 1.2.3.4."""
    try:found=ipaddress.ip_address(str(value or '').strip())
    except ValueError:return None
    return getattr(found,'ipv4_mapped',None) or found


@lru_cache
def own_networks():
    """The networks this container is on: its gateway is the host, everything else on them is another container."""
    try:lines=open('/proc/net/route',encoding='ascii').read().splitlines()[1:]
    except OSError:return ()
    number=lambda text:int.from_bytes(bytes.fromhex(text)[::-1],'big')
    rows=[line.split() for line in lines]
    return tuple(ipaddress.ip_network((number(r[1]),bin(number(r[7])).count('1'))) for r in rows if len(r)>7 and number(r[7]))


def networks(text):
    """TRUSTED_PROXIES: addresses or networks, comma separated. What cannot be read is not trusted."""
    found=[]
    for part in str(text or '').split(','):
        try:found+=[ipaddress.ip_network(part.strip(),strict=False)] if part.strip() else []
        except ValueError:pass
    return found


def local_proxy(ip):
    return any(ip.version==n.version and ip in n for n in (*map(ipaddress.ip_network,HOST),*own_networks(),*networks(settings().trusted_proxies)))


def source(connection):
    """(the caller's address, the local proxy that named it or ''). Read from the right: a caller can only add to the left."""
    peer=(connection.headers.get('x-real-ip') or (connection.client.host if connection.client else '') or '')[:64];at=address(peer)
    if at is None or not local_proxy(at):return peer,''
    for hop in reversed(connection.headers.get('x-forwarded-for','').split(',')):
        ip=address(hop)
        if ip is None:break
        if not local_proxy(ip):return str(ip),peer
    return peer,''


def in_tailnet(value):
    ip=address(value);return bool(ip and any(ip.version==n.version and ip in n for n in TAILSCALE))
