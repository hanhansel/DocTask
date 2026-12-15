# HTTPS for DocTask (Caddy + DuckDNS)

Everyone opens `https://<name>.duckdns.org`. DuckDNS points that name at the server's
**private** LAN address, so DocTask is only reachable inside the local network (or through a VPN
into it); nothing is forwarded from the internet. Caddy gets a Let's Encrypt certificate by
writing a TXT record at DuckDNS (DNS-01) and renews it by itself, so phones and laptops need
no certificate installed. HTTPS is **off** until it is switched on in the Controller's
**HTTPS** tab; until then DocTask works over `http://<server IP>:32425`.

Code: `controller/https.py` (settings, Caddyfile, DuckDNS, certificate check), the HTTPS tab
in `controller/main.py`, Caddy started by the supervisor in `controller/server_process.py`.

## 1. Caddy with the DuckDNS module

1. Download Caddy from <https://caddyserver.com/download>: platform **Windows amd64**, tick
   the plugin **`github.com/caddy-dns/duckdns`**, download.
2. Save it as **`caddy.exe`** next to the Controller: in the project folder when running from
   source, or in `<install folder>\caddy\caddy.exe` for an installed Controller. The plain
   Caddy download does not work: the HTTPS tab checks for the DuckDNS module.

## 2. One-time preparation

- **DuckDNS**: sign in at <https://www.duckdns.org>, add a name (for example `my-company`),
  copy the **token** shown at the top of the page.
- **Router**: give the server PC a fixed address (DHCP reservation), e.g. `192.168.1.20`.
- **Ports 80 and 443** on the server must be free (no IIS or other web server).
- The server needs normal outgoing internet (to reach DuckDNS and Let's Encrypt).
- The server's network must be a **Private** (or Domain) network in Windows: the firewall
  rule only opens on those.

## 3. Switch HTTPS on (Controller → HTTPS)

1. Fill in **DuckDNS name**, **DuckDNS token**, optionally a **Let's Encrypt email** (Let's
   Encrypt no longer sends expiry warnings; use **Check certificate** now and then), and pick
   the server's **IP** in the list.
2. **Point DuckDNS to this IP**: points the name at that IP and proves the token works.
3. **Check DNS**: the name must resolve to that IP. Also try `nslookup <name>.duckdns.org` on
   a phone on the local Wi-Fi: some routers refuse public names that point to local addresses
   ("DNS rebinding protection"); then add an exception for that name on the router, or a local
   DNS record for it.
4. **Test configuration**: Caddy present with the DuckDNS module, ports free, config valid.
5. Tick **Enable HTTPS** and click **Save & Apply** (one administrator prompt for the
   firewall). This also sets, together:
   - DocTask listens on `127.0.0.1` only (nobody can go around Caddy),
   - DocTask trusts the visitor address Caddy passes on, cookies are sent over HTTPS only,
   - the firewall opens 443 (and 80 for the redirect) on Private/Domain networks only.
6. **Stop Server**, then **Start Server**. The first certificate takes up to a minute or two;
   **Check certificate** shows when it is valid and until when.
7. Share the new address; old `http://<IP>:32425` bookmarks no longer work.

To go back, untick **Enable HTTPS**, **Save & Apply**, and restart the server.

## Troubleshooting

| Symptom | Where to look / what to do |
|---|---|
| Site not reachable after Start | `<data folder>\logs\caddy\caddy-console.log` and `caddy.log`; `logs\controller\server.log` |
| "Port 80/443 is already used" | Stop the other web server (IIS) or untick the http redirect (port 80) |
| DuckDNS "refused the request" | Wrong name or token; copy the token again from duckdns.org |
| Certificate not valid yet | Wait a minute and check again; Caddy retries on its own |
| Works on the server PC, not on phones | Router DNS rebinding protection (step 3), the phone is not on the local network, or the server's Windows network is set to Public |

Logins: staff accounts stay logged in for at most 12 hours (and until the browser closes),
technician phones for 30 days; changing a password logs out every other device of that
account. One device gets 20 failed logins per 15 minutes across all accounts.
