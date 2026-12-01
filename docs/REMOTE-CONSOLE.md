# The full dashboard on a phone

Use the same dashboard you use on the desktop. On an always-on machine, run a separate loopback listener for the remote address. The static phone summary is still read-only; the remote dashboard can change routing and spend policy. Do not expose the ordinary loopback console, its sign-in link, or its session cookie through a tunnel.

## Self-host behind Cloudflare Access

1. Choose a dedicated hostname on a domain you administer. Configure an Access self-hosted application for the **whole hostname**, with an Allow policy for your exact verified operator email. Require HTTPS and your identity provider's multifactor authentication. Do not create a bypass, wildcard identity rule or public fallback.
2. Install the optional verifier in a private environment on the dashboard host: `python3 -m venv .remote-env`, then `.remote-env/bin/pip install 'PyJWT[crypto]>=2.15.1,<3'`. The ordinary desktop console does not need it.
3. Start the remote listener with the same operator account, state and overlay as the desktop console. Supply the actual hostname, Access team slug, application audience tag and operator email. Use the same Python environment for the remote feature tests.

   ```sh
   .remote-env/bin/python scripts/remote_console.py \
     --origin "https://$DASHBOARD_HOST" --team "$ACCESS_TEAM" \
     --audience "$ACCESS_AUDIENCE" --owner "$OPERATOR_EMAIL"
   ```

4. Configure a dedicated Cloudflare Tunnel ingress for this hostname to `http://127.0.0.1:18768`. Preserve the external Host header. Leave unmatched hostnames at 404. The listener accepts only the configured Host, verifies Cloudflare's signed application token for that audience and operator, and checks origin and form token on every change. It does not trust a forwarded email or issue a local sign-in URL.
5. Check on a phone with Wi-Fi and VPN off: a signed-out browser must meet the login page, an unapproved identity must see no dashboard, and your own login must open the normal dashboard at `/`. Change a reversible model switch on a **fixture** first and check it survives reload. Test desktop Raycast separately. To roll back, remove this ingress and stop the remote listener; the local dashboard is unchanged.

This is single-operator hosting. Another operator self-hosts their own instance; a public demo must not point at your fleet. If the machine sleeps, the site is unavailable until it wakes.
