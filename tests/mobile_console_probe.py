"""Optional no-network mobile WebKit acceptance: python -m tests.mobile_console_probe."""
import http.client
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
from tests.test_remote_console import HOST, ORIGIN, RemoteDashboardTests


def main():
    fixture = RemoteDashboardTests()
    try:
        with sync_playwright() as pw:
            browser = pw.webkit.launch()
            fixture.setUp()  # only the console sees the temporary HOME, not browser discovery
            ctx = browser.new_context(**pw.devices["iPhone 14"])
            posts = []
            def relay(route):
                req = route.request
                url = urlsplit(req.url)
                if url.hostname != HOST:
                    return route.abort()  # no external resource, identity provider, or real account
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
            page = ctx.new_page()
            page.goto(ORIGIN, wait_until="networkidle")
            level = page.locator('form[action="/level"]:has(input[value="claude"]) button[value="high"]').first
            level.tap(timeout=5000)
            page.wait_for_function("""() => document.querySelector('form[action="/level"]:has(input[value="claude"]) button[value="high"][aria-checked="true"]') !== null""")
            page.reload(wait_until="networkidle")
            assert level.get_attribute("aria-checked") == "true", "changed level did not survive reload"
            assert ("/level",200) in posts or ("/level",303) in posts, posts
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), "horizontal overflow"
            print("Mobile WebKit: dashboard opened; tap saved fixture policy; reload retained it; no page overflow.")
            ctx.close()
            browser.close()
    finally:
        fixture.doCleanups()


if __name__ == "__main__":
    main()
