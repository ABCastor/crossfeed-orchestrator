"""Optional no-network Overview journey; OVERVIEW_SHOTS keeps the comparison frames."""
import json
import os
from pathlib import Path
from unittest.mock import patch
from playwright.sync_api import sync_playwright
from tests.mobile_console_probe import ORIGIN, RemoteDashboardTests, relay_console
from scripts import panel_prefs

ROOT = Path(__file__).resolve().parents[1]
GLANCE = json.loads((ROOT / 'menubar/mac/Fixtures/glance-round13.json').read_text())
NOW = '2026-11-27T10:02:00Z'


def check(browser, engine, width, height, theme):
    mobile = width < 500
    fixture = RemoteDashboardTests()
    ctx = browser.new_context(viewport={'width': width, 'height': height}, color_scheme=theme,
                              timezone_id='Europe/Rome', is_mobile=mobile, has_touch=mobile,
                              reduced_motion='reduce')
    try:
        if engine == 'chromium':
            ctx.grant_permissions(['clipboard-read', 'clipboard-write'], origin=ORIGIN)
        fixture.setUp()
        fixture.enterContext(patch.dict(os.environ, {'FLEET_PANEL_PREFS': str(fixture.app.state_dir / 'panel.json')}))
        panel_prefs.save({'refresh': {'on_open': False, 'every_minutes': 0}, 'last_tab': 'claude'})
        fixture.app.panel_payload = lambda: dict(GLANCE, generated_at=NOW, panel=panel_prefs.load())
        posts, errors = [], []
        relay_console(ctx, fixture, posts)
        page = ctx.new_page()
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.set_default_timeout(6000)
        def shot(view):
            if os.environ.get('OVERVIEW_SHOTS'):
                page.screenshot(path=str(Path(os.environ['OVERVIEW_SHOTS']) / f'{engine}-{width}-{view}-{theme}.png'))
        def metrics():
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth+1')
            if mobile:
                small = page.locator('#host :is(button,a,summary,[role=link]):visible, #sheet :is(button,select,input):visible, .nav a:visible, .phone-settings:visible').evaluate_all('''ns=>ns.filter(n=>{const r=n.getBoundingClientRect();return r.width<43.99||r.height<43.99}).map(n=>[n.tagName,n.className,n.getAttribute("type"),n.getAttribute("aria-label"),n.clientWidth,n.clientHeight])''')
                assert not small, small
        nav = page.get_by_role('navigation', name='Main')
        page.goto(ORIGIN, wait_until='networkidle')
        if not mobile:
            assert page.url == ORIGIN + '/'
            assert nav.bounding_box()['y'] < height / 2
            nav.get_by_text('Overview').click()
        page.wait_for_url(ORIGIN + '/overview')
        page.locator('.panel[data-tab=overview]').wait_for()
        metrics()
        shot('overview')
        resets = page.locator('.upcoming li')
        labels = resets.all_text_contents()
        assert len(labels) == 6 and all('weekly' in label.lower() or 'monthly' in label.lower() for label in labels), labels
        assert any('Fable weekly' in label for label in labels) and not any('5-hour' in label for label in labels)
        times = resets.locator('time').evaluate_all("ns=>ns.map(n=>Date.parse(n.dateTime))")
        assert times == sorted(times)
        assert page.locator('.find-lens,#global-search-input').count() == 0
        if not mobile:
            def boxes(selector):
                return page.locator(selector).evaluate_all('ns=>ns.map(n=>n.getBoundingClientRect().toJSON())')
            cards = boxes('.blk[data-block^="provider:"] .ocard')
            assert len(cards) == 4 and max(b['top'] for b in cards)-min(b['top'] for b in cards) < 1
            assert cards[-1]['right']-cards[0]['left'] >= width*.85
            modules = boxes('.blk:is([data-block=upcoming],[data-block=subscriptions],[data-block=tokens],[data-block=status])')
            assert len(modules) == 4 and all(abs(b['width'] - cards[0]['width']) < 1 for b in modules)
            # Variable-height cards pack independently: the next tile in each column
            # starts at its predecessor's bottom plus the gutter, not the tallest peer.
            blocks = boxes('.blk')
            for left in {round(b['left']) for b in blocks}:
                stack = sorted((b for b in blocks if round(b['left']) == left), key=lambda b: b['top'])
                assert all(abs(b['top'] - a['bottom'] - 6) < 1 for a, b in zip(stack, stack[1:])), stack
            assert boxes('[data-block=tokens] .spark')[0]['width'] >= modules[0]['width']*.8
            assert boxes('.blk[data-block=links]')[0]['height'] < 44
            assert boxes('.overview-links')[0]['bottom'] < height
        assert resets.evaluate_all("ns=>ns.every((n,i)=>!i || n.offsetTop >= ns[i-1].offsetTop+ns[i-1].offsetHeight)")
        chart = page.locator('[data-block=tokens] .spark')
        point = chart.locator('[data-point="3"] .point-zone')
        if mobile: point.tap()
        else: point.hover()
        label = chart.locator('[data-point="3"]').get_attribute('data-label')
        assert page.locator('[data-block=tokens] output').inner_text() == label and 'tokens' in label
        chart.focus(); chart.press('End')
        assert chart.get_attribute('aria-valuenow') == '14'
        assert 'tokens' in chart.get_attribute('aria-valuetext')
        page.locator('[data-act=arrange]').click()
        row = page.locator('#sheet [data-tile="upcoming"]')
        assert row.is_visible()
        row.locator('[data-toggle]').click()
        page.wait_for_function("!document.querySelector('.blk[data-block=upcoming]')")
        assert page.locator('.blk .ocard').count() == 4
        row.locator('[data-toggle]').click()
        page.locator('.blk[data-block=upcoming]').wait_for()
        page.locator('[data-sheet=close]').click()
        page.evaluate('window.scrollTo(0,0)')
        if mobile:
            # A normal drag or context press must not pick up a board tile or tab.
            tabs = page.locator('.tabs .tab')
            before = list(posts)
            await_order = page.evaluate('window.__api.order()')
            tabs.nth(1).drag_to(tabs.nth(3))
            page.locator('[data-block=subscriptions]').drag_to(page.locator('[data-block=tokens]'))
            tabs.nth(1).dispatch_event('contextmenu')
            assert page.locator('.cmenu,.lifted,.dragging').count() == 0
            assert page.evaluate('window.__api.order()') == await_order and posts == before
            assert page.locator('.mast .nav a').first.evaluate('a=>getComputedStyle(a).fontSize') == '13px'
            def knot():
                selected = page.locator('.mast :is(.nav a,.phone-settings)[aria-current]:visible')
                box = selected.bounding_box()
                dot = page.locator('.mast .here').bounding_box()
                assert dot['width'] == 8 and abs(dot['x']+4-box['x']-box['width']/2) < 1
                assert abs(dot['y']+4-nav.bounding_box()['y']-1) < 1
                return dot['x']
            # The browser simulators report a zero safe area. Exercise Safari's
            # toolbar case and the home-screen case against the same CSS geometry.
            for inset, clearance in ((0, 12), (34, 20)):
                page.evaluate('''([inset, corner]) => {
                    const css=document.documentElement.style;
                    css.setProperty('--safe-bottom', inset+'px');
                    css.setProperty('--corner', corner+'px')
                }''', [inset, clearance])
                knot()
                labels = page.locator('.mast .nav a,.mast .phone-settings')
                boxes = labels.evaluate_all('ns=>ns.map(n=>n.getBoundingClientRect().toJSON())')
                assert boxes[0]['left'] >= clearance and boxes[-1]['right'] <= width-clearance
                assert all(b['height'] >= 44 and b['width'] >= 44 for b in boxes)
                assert abs(height-boxes[0]['bottom']-inset*.45) < 1
                shot(f'overview-inset-{inset}')
            page.evaluate("for(const k of ['--safe-bottom','--corner']) document.documentElement.style.removeProperty(k)")
            start = knot()
            assert nav.bounding_box()['y'] >= height-80
            nav.get_by_text('Usage').click()
            assert knot() > start and nav.bounding_box()['y'] >= height-80
            page.locator('.phone-settings').click()
            assert knot() > start
            nav.get_by_text('Overview').click()
        page.locator('.ocard[data-goto=claude]').click()
        page.locator('.panel[data-tab=claude]').wait_for()
        metrics()
        shot('claude')
        page.go_back()
        page.locator('.panel[data-tab=overview]').wait_for()
        page.get_by_role('tab', name='More').click()
        page.locator('.panel[data-tab=more]').wait_for()
        metrics()
        if mobile:
            shot('more')
        page.locator('[data-more-id=openrouter-free]').click()
        copy = page.locator('[data-copy-model="anthropic/claude-sonnet-5.5"]')
        copy.click()
        page.get_by_text('Copied', exact=True).wait_for()
        if mobile:
            shot('model-copy')
        # Paste into an ordinary editable field. No clipboard permission shim or mock.
        page.evaluate('''() => {let t=document.createElement('textarea');t.id='paste-check';document.body.append(t);t.focus()}''')
        page.keyboard.press('Meta+v')
        assert page.locator('#paste-check').input_value() == 'anthropic/claude-sonnet-5.5'
        page.locator('#paste-check').evaluate('n=>n.remove()')
        page.locator('[data-act=settings]').click()
        metrics()
        page.locator('[data-set=show][data-value=left]').click()
        page.wait_for_function("document.querySelector('.panel').dataset.mode === 'left'")
        page.locator('[data-sheet=close]').click()
        page.reload(wait_until='networkidle')
        page.locator('.panel[data-mode=left]').wait_for()
        assert ('/panel/prefs', 200) in posts and panel_prefs.load()['show'] == 'left'
        # A change made by the menu, not this browser: reread the same preference file.
        prefs = panel_prefs.load()
        prefs['tiles']['overview'] = ['tokens', 'subscriptions', 'providers', 'links', 'alert']
        prefs['hidden_tiles']['overview'] = ['subscriptions']
        prefs['tabs'] = ['overview', 'codex', 'claude', *[t for t in prefs['tabs'] if t not in ('overview', 'codex', 'claude')]]
        panel_prefs.save(prefs)
        page.goto(ORIGIN + '/overview')
        page.locator('.panel[data-tab=overview]').wait_for()
        blocks = page.locator('.blk').evaluate_all("ns=>ns.map(n=>n.dataset.block)")
        assert blocks[0] == 'tokens' and 'subscriptions' not in blocks, blocks
        assert page.locator('.ocard').first.get_attribute('data-goto') == 'codex'
        before = blocks.index('upcoming')
        page.locator('[data-act=arrange]').click()
        with page.expect_response(lambda res: res.url.endswith('/panel/prefs') and res.request.method == 'POST') as saved:
            page.locator('[data-tile="upcoming"] [data-move=up]').click()
        assert saved.value.ok
        page.goto(ORIGIN + '/overview', wait_until='networkidle')
        blocks = page.locator('.blk').evaluate_all("ns=>ns.map(n=>n.dataset.block)")
        assert blocks.index('upcoming') == before - 1 and 'subscriptions' not in blocks
        assert panel_prefs.load()['tiles']['overview'] == prefs['tiles']['overview'], 'Web move changed the native order'
        assert not errors, errors
        print(f'{engine} {width}x{height} {theme}: navigation, provider, More, clipboard paste, persistent Left and layout OK', flush=True)
    finally:
        ctx.close()
        fixture.doCleanups()


if __name__ == '__main__':
    with sync_playwright() as pw:
        for engine in os.getenv('OVERVIEW_ENGINES', 'webkit chromium').split():
            browser = getattr(pw, engine).launch()
            try:
                for width, height in [(390, 844), (1440, 900)]:
                    for theme in ['light', 'dark']:
                        check(browser, engine, width, height, theme)
            finally:
                browser.close()
