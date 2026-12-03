"""Optional no-network mobile WebKit acceptance: python -m tests.mobile_console_probe."""
import http.client
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
from tests.test_remote_console import HOST, ORIGIN, RemoteDashboardTests


def relay_console(ctx, fixture, posts):
    """Relay only this synthetic origin to the local authenticated fixture."""
    def relay(route):
        req = route.request
        url = urlsplit(req.url)
        if url.hostname != HOST:
            return route.abort()
        headers = {"Host": HOST, "Cf-Access-Jwt-Assertion": "test-operator"}
        for k, v in req.all_headers().items():
            if k in {"origin", "sec-fetch-site", "content-type", "accept"}:
                headers[k] = v
        conn = http.client.HTTPConnection(*fixture.server.server_address, timeout=8)
        try:
            path = url.path + ("?" + url.query if url.query else "")
            conn.request(req.method, path, headers=headers, body=req.post_data_buffer)
            res = conn.getresponse()
            if req.method == "POST":
                posts.append((url.path, res.status))
            route.fulfill(status=res.status, body=res.read(), headers={
                k:v for k,v in res.getheaders() if k.lower() not in {"content-length","connection","transfer-encoding"}})
        finally:
            conn.close()
    ctx.route("**/*", relay)


def main(engine='webkit', viewport=None):
    fixture = RemoteDashboardTests()
    try:
        with sync_playwright() as pw:
            browser = getattr(pw, engine).launch()
            fixture.setUp()  # only the console sees the temporary HOME, not browser discovery
            device = dict(pw.devices["iPhone 14"]) if not viewport or viewport[0] < 500 else {}
            if viewport:
                device['viewport'] = dict(zip(('width', 'height'), viewport))
            ctx = browser.new_context(**device)
            posts = []
            relay_console(ctx, fixture, posts)
            page = ctx.new_page()
            page.goto(ORIGIN, wait_until="networkidle")
            if not viewport or viewport[0] <= 680:
                page.wait_for_url(ORIGIN + "/overview")
                page.get_by_role("navigation", name="Main").get_by_text("Providers").click()
            level = page.locator('form[action="/level"]:has(input[value="claude"]) button[value="high"]').first
            (level.tap if device.get('has_touch') else level.click)(timeout=5000)
            page.wait_for_function("""() => document.querySelector('form[action="/level"]:has(input[value="claude"]) button[value="high"][aria-checked="true"]') !== null""")
            page.reload(wait_until="networkidle")
            assert level.get_attribute("aria-checked") == "true", "changed level did not survive reload"
            assert ("/level",200) in posts or ("/level",303) in posts, posts
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), "horizontal overflow"
            print(f"{engine} {page.viewport_size}: dashboard opened; fixture policy saved; reload retained it; no page overflow.")
            ctx.close()
            browser.close()
    finally:
        fixture.doCleanups()


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--engine', choices=('webkit', 'chromium'), default='webkit')
    parser.add_argument('--viewport', type=int, nargs=2, metavar=('WIDTH', 'HEIGHT'))
    args = parser.parse_args()
    main(args.engine, args.viewport)
