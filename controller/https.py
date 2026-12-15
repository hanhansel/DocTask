"""HTTPS through Caddy and a DuckDNS name (no GUI): the Controller's HTTPS tab and the supervisor.

How it fits together:
- Everyone opens https://<name>.duckdns.org.  DuckDNS points that name at this PC's private
  LAN address, so it only works inside the local network (or over a VPN into it).
- Caddy (bundled caddy.exe with the DuckDNS module) gets a Let's Encrypt certificate by
  writing a TXT record at DuckDNS (DNS-01): no port forwarding, nothing to install on phones.
  It renews the certificate by itself while it runs.
- Caddy redirects http:// to https:// (port 80) and passes requests on to DocTask, which then
  only listens on 127.0.0.1 so nobody can go around Caddy.

The DuckDNS token is only ever handed to Caddy as an environment variable, never written
into the Caddyfile.
"""
import ipaddress
import os
import re
import socket
import ssl
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

DUCKDNS_SUFFIX = '.duckdns.org'
DUCKDNS_UPDATE_URL = 'https://www.duckdns.org/update'
DUCKDNS_MODULE = 'dns.providers.duckdns'
HTTPS_PORT = 443
HTTP_PORT = 80
PUBLIC_RESOLVERS = ('1.1.1.1', '8.8.8.8')
CREATE_NO_WINDOW = 0x08000000

_SUBDOMAIN = re.compile(r'^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$')
_TOKEN = re.compile(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$')
_EMAIL = re.compile(r'^[^@\s]+@[^@\s]+$')


def enabled(values):
    return str(values.get('HTTPS_ENABLED', '')).lower() == 'true'


def redirect_http(values):
    return str(values.get('HTTPS_REDIRECT_HTTP', 'true')).lower() == 'true'


def https_url(values):
    return f"https://{values.get('HTTPS_DOMAIN', '')}"


def subdomain(domain):
    return domain[:-len(DUCKDNS_SUFFIX)] if domain.endswith(DUCKDNS_SUFFIX) else domain


def normalize_settings(enabled_flag, domain, token, email, redirect, lan_ip):
    """Check the HTTPS tab and return the doctask.env values; raises ValueError with the problem.

    ``domain`` may be the full name or only the part before .duckdns.org.  When HTTPS is off
    only the format of what was typed is checked, so it can be filled in bit by bit.
    """
    domain = (domain or '').strip().lower()
    if domain and not domain.endswith(DUCKDNS_SUFFIX):
        domain += DUCKDNS_SUFFIX
    token = (token or '').strip().lower()
    email = (email or '').strip()
    lan_ip = (lan_ip or '').strip()
    if domain and not _SUBDOMAIN.match(subdomain(domain)):
        raise ValueError('The DuckDNS name may only hold lowercase letters, digits and hyphens, e.g. my-company.')
    if token and not _TOKEN.match(token):
        raise ValueError('Invalid DuckDNS token: copy the token from the duckdns.org page (format xxxxxxxx-xxxx-...).')
    if email and not _EMAIL.match(email):
        raise ValueError('Invalid Let\'s Encrypt email.')
    if lan_ip:
        try:
            address = ipaddress.ip_address(lan_ip)
        except ValueError:
            raise ValueError('Invalid server IP.') from None
        if address.version != 4 or not address.is_private:
            raise ValueError('The server IP must be an IPv4 address on the local network (e.g. 192.168.1.20).')
    if enabled_flag:
        missing = [label for label, value in (('the DuckDNS name', domain), ('the DuckDNS token', token)) if not value]
        if missing:
            raise ValueError('To turn HTTPS on, first fill in ' + ' and '.join(missing) + '.')
    return {
        'HTTPS_ENABLED': 'true' if enabled_flag else 'false',
        'HTTPS_DOMAIN': domain,
        'DUCKDNS_TOKEN': token,
        'HTTPS_EMAIL': email,
        'HTTPS_REDIRECT_HTTP': 'true' if redirect else 'false',
        'HTTPS_LAN_IP': lan_ip,
    }


def server_mode(values):
    """Settings that follow from HTTPS on or off: where DocTask listens, proxy trust, secure cookies.

    Written to doctask.env by the HTTPS tab and also forced on the server process by the
    supervisor, so a manual edit can never leave DocTask open around Caddy.
    """
    if enabled(values):
        return {'DOCTASK_INTERNAL_HOST': '127.0.0.1', 'TRUST_REVERSE_PROXY': 'true', 'SESSION_COOKIE_SECURE': 'true'}
    return {'DOCTASK_INTERNAL_HOST': '0.0.0.0', 'TRUST_REVERSE_PROXY': 'false', 'SESSION_COOKIE_SECURE': 'false'}


def firewall_ports(values):
    """Ports devices on the local network need: Caddy's with HTTPS, DocTask's own without."""
    if enabled(values):
        return [HTTPS_PORT, HTTP_PORT] if redirect_http(values) else [HTTPS_PORT]
    return [int(values.get('DOCTASK_INTERNAL_PORT', 32425))]


# ---------- Caddy ----------
def caddy_executable():
    """caddy.exe next to the packaged controller ({app}\\caddy), or caddy.exe in the project folder."""
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).parent / 'caddy' / 'caddy.exe'
    return Path(__file__).resolve().parents[1] / 'caddy.exe'


def caddy_folders(values):
    root = Path(values.get('DOCTASK_DATA_ROOT') or 'C:/DocTaskData') / 'caddy'
    logs = Path(values.get('LOG_ROOT') or Path(values.get('DOCTASK_DATA_ROOT') or 'C:/DocTaskData') / 'logs') / 'caddy'
    return {'root': root, 'data': root / 'data', 'config': root / 'config', 'logs': logs}


def caddyfile_path(values):
    return caddy_folders(values)['root'] / 'Caddyfile'


def _quoted(path):
    return '"' + str(path).replace('\\', '/') + '"'


def caddyfile_text(values):
    folders = caddy_folders(values)
    port = int(values.get('DOCTASK_INTERNAL_PORT', 32425))
    global_options = [
        '\tadmin off',
        '\tstorage file_system {',
        f"\t\troot {_quoted(folders['data'])}",
        '\t}',
    ]
    if values.get('HTTPS_EMAIL'):
        global_options.append(f"\temail {values['HTTPS_EMAIL']}")
    if not redirect_http(values):
        global_options.append('\tauto_https disable_redirects')
    global_options += [
        '\tlog {',
        f"\t\toutput file {_quoted(folders['logs'] / 'caddy.log')} {{",
        '\t\t\troll_size 10MiB',
        '\t\t\troll_keep 5',
        '\t\t}',
        '\t}',
    ]
    return '\n'.join([
        '# Written by the DocTask Server Controller (HTTPS tab); manual changes are overwritten.',
        '{',
        *global_options,
        '}',
        '',
        f"{values['HTTPS_DOMAIN']} {{",
        '\ttls {',
        '\t\tdns duckdns {env.DUCKDNS_TOKEN}',
        f"\t\tresolvers {' '.join(PUBLIC_RESOLVERS)}",
        '\t}',
        f'\treverse_proxy 127.0.0.1:{port}',
        '}',
        '',
    ])


def write_caddyfile(values):
    folders = caddy_folders(values)
    for key in ('root', 'data', 'config', 'logs'):
        folders[key].mkdir(parents=True, exist_ok=True)
    path = caddyfile_path(values)
    path.write_text(caddyfile_text(values), encoding='utf-8')
    return path


def caddy_environment(values, base=None):
    """Environment for caddy.exe: the token, and Caddy's own files kept under C:\\DocTaskData\\caddy."""
    folders = caddy_folders(values)
    environment = dict(base if base is not None else os.environ)
    environment['DUCKDNS_TOKEN'] = values.get('DUCKDNS_TOKEN', '')
    environment['XDG_DATA_HOME'] = str(folders['data'])
    environment['XDG_CONFIG_HOME'] = str(folders['config'])
    return environment


def caddy_command(values):
    return [str(caddy_executable()), 'run', '--config', str(caddyfile_path(values)), '--adapter', 'caddyfile']


def _run_caddy(arguments, values, timeout=30):
    result = subprocess.run(
        [str(caddy_executable()), *arguments], capture_output=True, text=True, timeout=timeout,
        env=caddy_environment(values), creationflags=CREATE_NO_WINDOW if sys.platform == 'win32' else 0,
    )
    return result.returncode, (result.stdout + result.stderr).strip()


def check_caddy(values):
    """Problems that stop HTTPS from starting, in the words shown on the tab; [] when ready."""
    problems = []
    executable = caddy_executable()
    if not executable.is_file():
        return [f'caddy.exe was not found ({executable}). Reinstall the Controller from an installer that includes Caddy.']
    try:
        code, output = _run_caddy(['list-modules'], values)
        if code != 0 or DUCKDNS_MODULE not in output:
            problems.append('This caddy.exe does not include the DuckDNS module (caddy-dns/duckdns). '
                            'Download it again from caddyserver.com/download with the duckdns plugin.')
    except (OSError, subprocess.SubprocessError) as error:
        problems.append(f'caddy.exe cannot be run: {error}')
    if not values.get('HTTPS_DOMAIN') or not values.get('DUCKDNS_TOKEN'):
        problems.append('The DuckDNS name and token are not filled in yet.')
    if not problems:
        try:
            write_caddyfile(values)
            code, output = _run_caddy(['validate', '--config', str(caddyfile_path(values)), '--adapter', 'caddyfile'],
                                      values)
            if code != 0:
                problems.append(f'Caddy refused the configuration: {output[-400:]}')
        except (OSError, subprocess.SubprocessError) as error:
            problems.append(f'The Caddy configuration cannot be checked: {error}')
    return problems


def ports_in_use(values):
    """Caddy's ports already taken by another program (only meaningful while DocTask is stopped)."""
    from controller.deployment import port_is_available
    return [port for port in firewall_ports({**values, 'HTTPS_ENABLED': 'true'})
            if not port_is_available('0.0.0.0', port)]


# ---------- DuckDNS and DNS ----------
def lan_addresses():
    """This PC's private IPv4 addresses, the one used to reach other networks first."""
    found = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(('8.8.8.8', 80))  # no packet is sent; it only picks the outgoing address
            found.append(probe.getsockname()[0])
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            found.append(info[4][0])
    except OSError:
        pass
    unique = []
    for address in found:
        try:
            if ipaddress.ip_address(address).is_private and not address.startswith('127.') and address not in unique:
                unique.append(address)
        except ValueError:
            continue
    return unique


def update_duckdns(values, ip):
    """Point the DuckDNS name at ``ip``; returns (ok, message).  Also proves the token works."""
    import requests
    try:
        response = requests.get(DUCKDNS_UPDATE_URL, timeout=15, params={
            'domains': subdomain(values.get('HTTPS_DOMAIN', '')),
            'token': values.get('DUCKDNS_TOKEN', ''),
            'ip': ip,
        })
    except requests.RequestException as error:
        return False, f'DuckDNS cannot be reached: {error}'
    if response.text.strip().startswith('OK'):
        return True, f"{values.get('HTTPS_DOMAIN')} now points to {ip}."
    return False, 'DuckDNS refused the request: check the DuckDNS name and token.'


def resolve(domain):
    """The IPv4 address ``domain`` resolves to on this PC, or None."""
    try:
        return socket.gethostbyname(domain)
    except OSError:
        return None


def certificate_status(values, timeout=5):
    """(ok, expiry or None, message) of the certificate Caddy serves on this PC right now."""
    domain = values.get('HTTPS_DOMAIN', '')
    context = ssl.create_default_context()
    try:
        with socket.create_connection(('127.0.0.1', HTTPS_PORT), timeout=timeout) as raw:
            with context.wrap_socket(raw, server_hostname=domain) as tls:
                certificate = tls.getpeercert()
    except ssl.SSLCertVerificationError as error:
        return False, None, f'The certificate is not valid yet ({error.verify_message}). Caddy may still be getting it.'
    except OSError as error:
        return False, None, f'Caddy is not answering on port 443 yet ({error}).'
    expiry = datetime.fromtimestamp(ssl.cert_time_to_seconds(certificate['notAfter']), tz=timezone.utc)
    return True, expiry, f"The certificate is valid until {expiry.astimezone().strftime('%d-%m-%Y %H:%M')}."
