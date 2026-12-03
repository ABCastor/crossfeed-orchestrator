# Open your Crossfeed dashboard from your phone

The dashboard runs on the computer where you installed Crossfeed. Your phone gets the same controls, including the switches that change how much the fleet can spend. For one person with their own phone, use Tailscale: you don't need a domain, a public website or a router change. If you want to sign in from a browser without a phone app, use [Cloudflare Access](#browser-only-alternative-cloudflare-access).

## Recommended: Tailscale on your computer and phone

1. [Install Tailscale](https://tailscale.com/download) on both devices, sign in with the same personal account and connect both. Accept the VPN permission on the phone. Tailscale calls your private network a *tailnet*. The [Personal plan](https://tailscale.com/pricing) costs $0 for personal use and includes up to six users and unlimited user devices. Crossfeed allows only the one login you specify below.
2. On the Crossfeed computer, use [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve) to give the phone a private HTTPS address. On Mac, if `tailscale` isn't on your PATH, use `/Applications/Tailscale.app/Contents/MacOS/Tailscale` in its place. Use a computer where the Serve address isn't already in use for another site. Leave port `18769` dedicated to Serve: don't point any other proxy at it.

   ```sh
   tailscale serve --bg 18769
   ```

   Follow the approval link if prompted to enable HTTPS. Serve prints an address ending in `.ts.net` under **Available within your tailnet**. Use **Serve**, not Funnel, which publishes to the internet.

3. On the same computer, run the following as the user who runs your desktop dashboard. Replace the example address with the one Serve prints (no trailing slash), and the email with your exact Tailscale login. Keep the command running.

   ```sh
   crossfeed remote --tailscale --origin https://machine.example-tailnet.ts.net --owner you@example.com
   ```

4. On your phone, turn off Wi-Fi, leave Tailscale connected and open the Serve address in your browser. You should see your dashboard without another password. Disconnect Tailscale and reload: you should no longer reach it. A different tailnet user should see no dashboard even if their device has network access to the computer.

Serve removes caller-supplied identity headers and supplies the signed-in user's login. Crossfeed requires that exact login on each request. If you see **Signed out**, check `--owner` against the phone's Tailscale account. Use a personal, untagged phone: Serve doesn't supply a user's identity for a tagged device. **Use this route only on a trusted computer.** A process running there can reach the localhost listener directly and supply headers itself. Use Cloudflare below if you need Crossfeed to check a signed token instead.

To stop, press Ctrl-C in the Crossfeed terminal and remove just this Serve route:

```sh
tailscale serve --https=443 off
```

## Browser-only alternative: Cloudflare Access

[Cloudflare Tunnel and Access](https://developers.cloudflare.com/cloudflare-one/setup/secure-private-apps/private-web-app/) give you a public address with a login page in front of it. You need an active domain on your Cloudflare account. The [Free plan](https://blog.cloudflare.com/teams-plans/) covers up to 50 users; domain registration and renewal are separate. Cloudflare asks for payment details during [Zero Trust setup](https://developers.cloudflare.com/cloudflare-one/setup/) even on the Free plan. No phone app or inbound router port is required.

1. In Cloudflare One, choose **Get Started → Set up secure access to private apps from any browser → Connect a private web application**. Use a dedicated hostname such as `dashboard.example.com`. Set the service to HTTP, address `127.0.0.1`, port **18768**. Allow **only your exact email** on the whole hostname, with no Bypass policy, wildcard or unprotected path. Create a dedicated tunnel and follow the dashboard's connector instructions on the Crossfeed computer. Keep its credentials private. Preserve the incoming Host header and leave unmatched hostnames at 404.
2. Choose your identity provider with MFA, or enable [One-time PIN](https://developers.cloudflare.com/cloudflare-one/integrations/identity-providers/one-time-pin/) for this application under **Zero Trust → Integrations → Identity providers**. The PIN goes to the allowed mailbox and expires in ten minutes; protect that mailbox with MFA. The [application session](https://developers.cloudflare.com/cloudflare-one/access-controls/access-settings/session-management/) defaults to 24 hours and can last up to a month. A longer session leaves a lost phone signed in longer.
3. Copy the application audience tag (AUD) from the Access application's details. The team slug is the part before `.cloudflareaccess.com` in your Zero Trust team domain. In a terminal on the Crossfeed computer, install the optional verifier in a private Python environment:

   ```sh
   python3 -m venv "$HOME/.local/share/crossfeed/remote-env"
   "$HOME/.local/share/crossfeed/remote-env/bin/pip" install 'PyJWT[crypto]>=2.15.1,<3'
   ```

4. Run this as the desktop dashboard user. Replace the hostname, team slug, audience tag and email. If your desktop uses custom state or an overlay, pass the same `--state-dir` and `--overlay` on either route.

   ```sh
   CROSSFEED_PYTHON="$HOME/.local/share/crossfeed/remote-env/bin/python" \
     crossfeed remote --origin https://dashboard.example.com \
       --team YOUR_TEAM_SLUG --audience YOUR_APPLICATION_AUD --owner you@example.com
   ```

5. On cellular with VPN off, open the address in a private browser tab. Cloudflare should ask you to sign in. An unapproved email must not see the dashboard; your login should open it. Crossfeed checks the signature, issuer, expiration, audience and owner of the application token itself. A forwarded email is not enough. To stop sharing, remove the hostname's tunnel route and stop the remote listener.

## What stays on the computer

Both routes serve a separate listener bound to `127.0.0.1`. **Never forward the ordinary console on port 8768, its sign-in link or its cookie.** Don't use a bare tunnel or router port forwarding. The remote listener accepts only the configured hostname and checks the page origin and form token on changes. To check a write, use a test overlay and state directory first: change a reversible model switch and reload. Your existing desktop sign-in should still work separately.

The host must stay awake. Restart the remote command after a reboot, or run that same command with your user service manager. Keep your phone locked, protect your login with MFA, and revoke lost devices in Tailscale or revoke your Cloudflare Access session. For Cloudflare PIN login, also secure the mailbox before signing back in.
