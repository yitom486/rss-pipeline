"""Canonical public article addresses and bounded batch fields."""
import ipaddress
from urllib.parse import urlsplit, urlunsplit, unquote


class BatchError(ValueError):
    def __init__(self,code,status=422):
        super().__init__(code)
        self.status=status


def text(value,name,limit,required=True):
    if value is None and not required:return ''
    if not isinstance(value,str) or len(value)>limit or (required and not value.strip()):
        raise BatchError('invalid_'+name)
    return value.strip()


def public_url(value):
    value=text(value,'url',2048)
    try:
        p=urlsplit(value)
        if p.scheme not in ('http','https') or not p.hostname or p.username or p.password or any(c.isspace() for c in value):raise ValueError()
        host=p.hostname.lower()
        if host=='localhost' or host.endswith(('.local','.internal')):raise ValueError()
        try:
            address=ipaddress.ip_address(host)
        except ValueError:
            address=None
        if address is not None and not address.is_global:raise ValueError()
        port=p.port
        netloc=('['+host+']' if ':' in host else host)
        if port and (p.scheme,port) not in (('https',443),('http',80)):netloc+=':'+str(port)
        # Hash routers identify actual articles; plain anchor fragments do not.
        fragment=p.fragment if p.fragment.startswith(('/','!')) else ''
        query='&'.join(part for part in p.query.split('&') if part
                       and not unquote(part.partition('=')[0]).lower().startswith('utm_')
                       and unquote(part.partition('=')[0]).lower() not in ('fbclid','gclid'))
        return urlunsplit((p.scheme,netloc,p.path or '/',query,fragment))
    except (ValueError,TypeError):raise BatchError('invalid_public_url') from None
