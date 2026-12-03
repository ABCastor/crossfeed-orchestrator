"""Optional Playwright board acceptance. Set TILE_SHOTS to save the tested views."""
import os
from pathlib import Path
from playwright.sync_api import sync_playwright
from tests.mobile_console_probe import ORIGIN, RemoteDashboardTests, relay_console


def check(browser, engine, width, height, theme, shots):
    fixture = RemoteDashboardTests()
    ctx = browser.new_context(viewport={'width': width, 'height': height}, color_scheme=theme,
                              is_mobile=width < 500, has_touch=width < 500, reduced_motion='reduce')
    try:
        fixture.setUp()
        posts, errors = [], []
        relay_console(ctx, fixture, posts)
        page = ctx.new_page()
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.set_default_timeout(6500)
        def open_providers(navigate):
            # networkidle can precede the dashboard's delayed first refresh. A reload
            # then cancels its request in WebKit. Verify the real snapshot first.
            with page.expect_response(ORIGIN + '/snapshot') as seen:
                navigate()
            response = seen.value
            assert response.ok and response.finished() is None, response.status

        for path in ('/usage', '/settings', '/benchmarks', '/'):
            if path == '/':
                open_providers(lambda: page.goto(ORIGIN + '/?section=providers', wait_until='networkidle'))
            else:
                page.goto(ORIGIN + path, wait_until='networkidle')
            tiles = page.locator('.board-tile:visible')
            assert tiles.count() >= 2, (path, errors)
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth+1'), path
            cols = page.locator('.tile-grid').evaluate("g=>getComputedStyle(g).gridTemplateColumns.split(' ').length")
            assert cols == (1 if width < 500 else 2), (path, cols)
            if width < 500:
                small = page.locator('main :is(a,button,select,summary,input:not([type=hidden])):visible, .mast :is(a,button):visible').evaluate_all('''nodes=>nodes.flatMap(n=>{
                    const r=n.getBoundingClientRect();return r.width<43.99||r.height<43.99?[[n.tagName,n.className,Math.round(r.width),Math.round(r.height)]]:[];})''')
                assert not small, (path, small[:12])
            if path == '/usage' and width >= 761:
                broken = page.locator('.us-table thead th').evaluate_all(r'''headers => headers.flatMap(th => {
                    const node = th.firstChild;
                    if (node?.nodeType !== Node.TEXT_NODE) return [];
                    return Array.from(node.textContent.matchAll(/\S+/g)).flatMap(m => {
                        const range = document.createRange(); range.setStart(node,m.index);
                        range.setEnd(node,m.index+m[0].length);
                        return range.getClientRects().length > 1 ? [m[0]] : [];
                    });
                })''')
                assert not broken, ('split header words', broken)
            if shots:
                page.screenshot(path=str(shots / f'{engine}-{width}-{theme}-{path.strip("/") or "providers"}.png'))
        page.get_by_role('button', name='Arrange tiles').click()
        grips = page.locator('.tile-grip:visible')
        first = tiles.first.get_attribute('data-tile')
        grips.first.drag_to(grips.nth(1))
        assert tiles.nth(1).get_attribute('data-tile') == first, 'drag did not reorder'
        tiles.nth(1).locator('.tile-toggle').click()
        page.get_by_role('button', name='Done arranging').click()
        open_providers(lambda: page.reload(wait_until='networkidle'))
        tile = page.locator(f'[data-tile="{first}"]')
        assert not tile.is_visible()
        page.get_by_role('button', name='Arrange tiles').click()
        assert tiles.nth(1).get_attribute('data-tile') == first
        tile.locator('.tile-toggle').click()
        page.get_by_role('button', name='Done arranging').click()
        tile.locator('.tile-focus').click()
        assert tiles.count() == 1 and tile.locator('.tile-focus').get_attribute('aria-expanded') == 'true'
        page.get_by_role('button', name='Back to board').click()
        level = page.locator('form[action="/level"]:has(input[value="claude"]) button[value="high"]').first
        (level.tap if width < 500 else level.click)()
        page.wait_for_function('document.querySelector(\'form[action="/level"]:has(input[value="claude"]) button[value="high"][aria-checked="true"]\')')
        open_providers(lambda: page.reload(wait_until='networkidle'))
        assert level.get_attribute('aria-checked') == 'true' and any(p == '/level' and s in (200,303) for p,s in posts)
        assert not errors, errors
        print(f'{engine} {width}x{height} {theme}: four boards, drag, remove/add, expand, persisted layout and setting OK', flush=True)
    finally:
        ctx.close()
        fixture.doCleanups()


if __name__ == '__main__':
    shots = Path(os.environ['TILE_SHOTS']).resolve() if os.environ.get('TILE_SHOTS') else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        for engine in os.getenv('TILE_ENGINES','chromium webkit').split():
            browser = getattr(pw, engine).launch()
            try:
                for width,height in [(390,844),(1440,900)]:
                    for theme in ['light','dark']:
                        check(browser, engine, width, height, theme, shots)
            finally:
                browser.close()
