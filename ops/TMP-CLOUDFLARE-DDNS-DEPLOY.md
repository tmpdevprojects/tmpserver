# Automatic public-IP updates for `play.tmpserver.com`

This updater checks the host's public IPv4 at boot and every five minutes. It updates only the existing DNS-only Cloudflare A record for `play.tmpserver.com`, and only when the address changes. It will not create a record, change other hostnames, alter the proxy/TTL settings, or touch Minecraft data. It refuses to run if the expected record is missing, ambiguous, or proxied. The token is stored on the Linux host in a dedicated root-only file; never commit it or paste it into chat. This does not read or modify `/etc/tmpserver/host-agent.env`.

The Cloudflare API token should be scoped to the `tmpserver.com` zone only, with `Zone:Zone:Read` and `Zone:DNS:Edit`. Cloudflare's DNS Edit permission includes read/list access, so a separate DNS Read permission is unnecessary. Do not use the account Global API Key. Keep `play.tmpserver.com` **DNS-only**: Cloudflare's normal HTTP proxy does not proxy Minecraft Bedrock traffic.

## Install on the Linux host

After this repository revision is available on the host, run:

```bash
cd /opt/tmpserver/app || exit 1
sudo install -o root -g root -m 0750 \
  ops/tmpserver-cloudflare-ddns.py /usr/local/sbin/tmpserver-cloudflare-ddns.py
sudo install -o root -g root -m 0644 \
  ops/tmpserver-cloudflare-ddns.service /etc/systemd/system/tmpserver-cloudflare-ddns.service
sudo install -o root -g root -m 0644 \
  ops/tmpserver-cloudflare-ddns.timer /etc/systemd/system/tmpserver-cloudflare-ddns.timer
sudo install -d -o root -g root -m 0700 /etc/tmpserver
sudo install -o root -g root -m 0600 /dev/null /etc/tmpserver/cloudflare-ddns.env
sudoedit /etc/tmpserver/cloudflare-ddns.env
```

Put exactly this single setting in the file, replacing the placeholder with the new token value:

```text
CF_API_TOKEN=PASTE_THE_SCOPED_TOKEN_HERE
```

Save and exit the editor. Then enable the timer and perform one immediate run:

```bash
sudo chmod 0600 /etc/tmpserver/cloudflare-ddns.env
sudo systemctl daemon-reload
sudo systemctl enable --now tmpserver-cloudflare-ddns.timer
sudo systemctl start tmpserver-cloudflare-ddns.service
sudo systemctl --no-pager --full status tmpserver-cloudflare-ddns.service
sudo journalctl -u tmpserver-cloudflare-ddns.service -n 20 --no-pager -o cat
sudo systemctl list-timers tmpserver-cloudflare-ddns.timer --no-pager
```

A successful run reports that the A record was `updated` or `unchanged`; the token itself is never printed. If it reports an HTTP 403, verify the three scoped token permissions and zone scope without displaying the token. The timer retries on its next interval.

## Important network detail

The updater handles only a change to the **public/WAN IPv4**. It cannot change the router's port-forward target. Reserve the host's current LAN address (`192.168.1.79`, based on the latest user output) in the router's DHCP settings, and keep forwarding Bedrock TCP and UDP port `19132` to that reserved address. Java remains TCP `25565`. If the ISP uses CGNAT or blocks inbound traffic, a DNS update alone cannot make the server reachable.
