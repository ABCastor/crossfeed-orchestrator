/* Crossfeed Orchestrator's console page. Progressive enhancement: every control is a plain form the
   server accepts without this script. With it, a click changes the page in the same frame (a switch
   flips at once, then is confirmed or put back), nothing reloads, and saves go one at a time so the
   last click always wins. The pure parts are exported for tests; boot() wires the page. */
const Crossfeed = (() => {
  // "/" opens search when not typing; Cmd-K (Mac) or Ctrl-K (elsewhere) opens it always.
  function searchShortcut(event) {
    if ((event.metaKey || event.ctrlKey) && !event.altKey && !event.shiftKey && String(event.key).toLowerCase() === 'k') return 'k';
    if (event.key === '/' && !event.metaKey && !event.ctrlKey && !event.altKey && !isTyping(event.target)) return '/';
    return null;
  }
  function isTyping(target) {
    return Boolean(target && target.matches && target.matches('input, textarea, select, [contenteditable=""], [contenteditable="true"]'));
  }
  function isMac(nav) {
    const platform = (nav && (nav.userAgentData?.platform || nav.platform || nav.userAgent)) || '';
    return /mac|iphone|ipad|ipod/i.test(platform);
  }
  function keyHint(nav) { return isMac(nav) ? '⌘K' : 'Ctrl K'; }

  // Saves: one at a time, newest wins. Each change is shown at once (apply), sent in order, and
  // confirmed by the server's answer. A failed save puts back the last confirmed value, unless a
  // newer click on the same control has already replaced it.
  function createSaver({send, onConfirmed, onFailed}) {
    let queue = Promise.resolve();
    let seq = 0;
    const latest = new Map();
    function save(key, request) {
      const mine = ++seq;
      latest.set(key, mine);
      const run = queue.then(async () => {
        try {
          const data = await send(request);
          if (latest.get(key) === mine) latest.delete(key);
          onConfirmed(data, key, latest.has(key));
          return true;
        } catch (error) {
          const newer = latest.get(key) !== mine;
          if (!newer) latest.delete(key);
          onFailed(key, newer, error);
          return false;
        }
      });
      queue = run.catch(() => false);
      return run;
    }
    return {save, pending: key => latest.has(key), busy: () => latest.size > 0, get revision() { return seq; }};
  }

  // What a provider's switches add up to, in the words console.py writes for the same state.
  // models: [{name, on}], notes: the server's note for each state (they travel on the page).
  function switchView(models, notes) {
    const on = models.filter(model => model.on);
    if (!models.length) return {state: 'auto', label: 'Crossfeed decides', note: notes.empty || ''};
    if (on.length === models.length) {
      return models.length === 1 ? {state: 'only', label: models[0].name, note: notes.only || ''}
                                 : {state: 'all', label: 'All enabled', note: notes.all || ''};
    }
    if (!on.length) return {state: 'none', label: 'None on', note: notes.none || ''};
    if (on.length === 1) return {state: 'one', label: `Only ${on[0].name} on`, note: notes.one || ''};
    return {state: 'some', label: `${on.length} of ${models.length} on`, note: notes.some || ''};
  }
  // "<model>=on" or "<model>=off": what a switch sends; the state, never a flip.
  function splitChange(text) {
    const at = String(text).lastIndexOf('=');
    return at < 0 ? [String(text), ''] : [text.slice(0, at), text.slice(at + 1)];
  }

  // Copy: the Clipboard API where the page may use it, else the older select-and-copy; true when it worked.
  async function copyText(text, nav, doc) {
    try {
      if (nav && nav.clipboard && nav.clipboard.writeText) { await nav.clipboard.writeText(text); return true; }
    } catch (_) { /* fall through to the older way */ }
    if (!doc || !doc.createElement) return false;
    const focused = doc.activeElement;
    const area = doc.createElement('textarea');
    area.value = text; area.setAttribute('readonly', ''); area.className = 'vh';
    doc.body.append(area); area.select();
    let done = false;
    try { done = doc.execCommand('copy'); } catch (_) { done = false; }
    area.remove();
    focused?.focus({preventScroll: true});
    return done;
  }

  // The share card as a picture. `measure(text, font)` gives a width in px, so the layout is testable without a canvas.
  // lines: [[kind, text], ...] as written by sharing.py; returns the draw operations and the card's height.
  const CARD_STYLE = {
    title: {font: '600 26px Georgia, serif', gap: 0, line: 34}, sub: {font: '400 15px system-ui, sans-serif', gap: 4, line: 22},
    plan: {font: '600 17px system-ui, sans-serif', gap: 26, line: 24, rule: true}, row: {font: '400 16px system-ui, sans-serif', gap: 6, line: 23},
    total: {font: '600 20px Georgia, serif', gap: 28, line: 28, rule: true}, note: {font: '400 13px system-ui, sans-serif', gap: 22, line: 19},
  };
  function wrapWords(text, width, measure, font) {
    const out = [];
    let line = '';
    for (const word of String(text).split(/\s+/).filter(Boolean)) {
      const next = line ? `${line} ${word}` : word;
      if (line && measure(next, font) > width) { out.push(line); line = word; } else line = next;
    }
    if (line) out.push(line);
    return out.length ? out : [''];
  }
  function cardLayout(lines, measure, width = 720, pad = 36) {
    const ops = [];
    let y = pad;
    for (const [kind, text] of lines) {
      const style = CARD_STYLE[kind] || CARD_STYLE.row;
      y += style.gap;
      if (style.rule) ops.push({kind: 'rule', y: y - style.gap / 2, x: pad, width: width - 2 * pad, strong: kind === 'total'});
      for (const line of wrapWords(text, width - 2 * pad, measure, style.font)) {
        y += style.line;
        ops.push({kind, text: line, x: pad, y: y - 6, font: style.font});
      }
    }
    return {ops, width, height: y + pad};
  }
  function drawCard(doc, lines, colors) {
    const canvas = doc.createElement('canvas');
    const ctx = canvas.getContext('2d');
    const layout = cardLayout(lines, (text, font) => { ctx.font = font; return ctx.measureText(text).width; });
    const scale = 2;
    canvas.width = layout.width * scale; canvas.height = layout.height * scale;
    ctx.scale(scale, scale);
    ctx.fillStyle = colors.paper; ctx.fillRect(0, 0, layout.width, layout.height);
    for (const op of layout.ops) {
      if (op.kind === 'rule') {
        ctx.fillStyle = op.strong ? colors.strong : colors.rule; ctx.fillRect(op.x, op.y, op.width, 1);
        continue;
      }
      ctx.font = op.font;
      ctx.fillStyle = op.kind === 'sub' || op.kind === 'note' ? colors.quiet : colors.ink;
      ctx.fillText(op.text, op.x, op.y);
    }
    return canvas;
  }

  // FLIP: read the visible positions, move the real nodes, then animate back from those positions.
  // WAAPI never writes inline transforms; cancel/finish leaves the final layout immediately usable.
  function createOrderMotion(doc, win) {
    const preference = win.matchMedia?.('(prefers-reduced-motion: reduce)');
    const active = new Map();
    let bounds = new Map();
    let boundsScrollX = 0, boundsScrollY = 0;
    let anchorFrame = null, anchorOriginal = null;
    function settledRect(node) {
      const rect = bounds.get(node);
      if (!rect) return null;
      const dx = (win.scrollX || 0) - boundsScrollX, dy = (win.scrollY || 0) - boundsScrollY;
      return {left: rect.left - dx, right: rect.right - dx, top: rect.top - dy, height: rect.height};
    }
    const stop = () => { for (const animation of active.values()) animation.cancel(); active.clear(); };
    preference?.addEventListener?.('change', event => { if (event.matches) stop(); });
    function change(mutate) {
      const nodes = [...doc.querySelectorAll('.pool, .opt')]
        .filter(node => !node.matches('.pool') || !node.parentElement?.closest('.pool'));
      const before = new Map(nodes.map(node => [node, node.getBoundingClientRect?.()]));
      stop();
      const anchor = doc.documentElement;
      if (anchorOriginal === null) anchorOriginal = anchor?.style?.overflowAnchor || '';
      if (anchorFrame !== null) win.cancelAnimationFrame?.(anchorFrame);
      const scrollX = win.scrollX || 0, scrollY = win.scrollY || 0;
      if (anchor?.style) anchor.style.overflowAnchor = 'none';
      mutate();
      void anchor?.offsetHeight;
      win.scrollTo?.(scrollX, scrollY);
      anchorFrame = win.requestAnimationFrame?.(() => {
        win.scrollTo?.(scrollX, scrollY);
        if (anchor?.style) anchor.style.overflowAnchor = anchorOriginal;
        anchorOriginal = null; anchorFrame = null;
      });
      if (preference?.matches) return;
      const after = new Map(nodes.map(node => [node, node.getBoundingClientRect?.()]));
      bounds = after;
      boundsScrollX = win.scrollX || 0; boundsScrollY = win.scrollY || 0;
      for (const node of nodes) {
        const first = before.get(node), last = after.get(node);
        if (!first?.height || !last?.height || !node.animate) continue;
        let x = first.left - last.left, y = first.top - last.top;
        // Model rows inherit their card's motion. Animate only the remainder to avoid moving twice.
        const modelPool = node.matches('.opt') ? node.closest('.pool') : null;
        const parent = modelPool?.closest('[data-pool-members]') || modelPool;
        if (parent && before.get(parent)?.height && after.get(parent)?.height && parent.animate) {
          x -= before.get(parent).left - after.get(parent).left;
          y -= before.get(parent).top - after.get(parent).top;
        }
        if (!Number.isFinite(x) || !Number.isFinite(y) || (Math.abs(x) < .5 && Math.abs(y) < .5)) continue;
        const animation = node.animate([{transform: `translate(${x}px, ${y}px)`}, {transform: 'none'}],
          {duration: 220, easing: 'cubic-bezier(0.16, 1, 0.3, 1)'});
        active.set(node, animation);
        animation.onfinish = animation.oncancel = () => {
          if (active.get(node) === animation) active.delete(node);
        };
      }
    }
    return {change, targetAt(nodes, x, y) {
      // Hit-test the settled layout during motion, so a row sliding under a stationary pointer
      // cannot turn the previous insertion into a different insertion on the next pointer event.
      if (!active.size) return doc.elementFromPoint?.(x, y);
      return nodes.find(node => {
        const rect = settledRect(node);
        return rect && x >= rect.left && x < rect.right && y >= rect.top && y < rect.top + rect.height;
      });
    }, rect: node => active.size && settledRect(node) || node.getBoundingClientRect()};
  }

  function wireOrderHandle(handle, actions) {
    let pointer = null, frame = null, position = null;
    const win = handle.ownerDocument?.defaultView;
    function stopScroll() {
      if (frame !== null) win?.cancelAnimationFrame?.(frame);
      frame = null; position = null;
    }
    function scrollEdge() {
      frame = null;
      if (pointer === null || !position || !win) return;
      const band = 64, y = position.y, height = win.innerHeight;
      const velocity = y < band ? -Math.min(12, (band - y) / 5) :
        y > height - band ? Math.min(12, (y - height + band) / 5) : 0;
      if (velocity) {
        const before = win.scrollY;
        win.scrollBy(0, velocity);
        if (win.scrollY !== before) {
          actions.locate(position.x, position.y);
          // An edge scroll can reorder the captured node without a pointermove event.
          if (pointer !== null) handle.setPointerCapture?.(pointer);
        }
      }
      if (pointer !== null) frame = win.requestAnimationFrame(scrollEdge);
    }
    handle.addEventListener('keydown', event => {
      if (!['ArrowUp', 'ArrowDown', 'Enter', 'Escape'].includes(event.key)) return;
      event.preventDefault();
      if (event.key === 'Escape' || event.key === 'Enter') {
        const captured = pointer; pointer = null; stopScroll();
        if (captured !== null && handle.hasPointerCapture?.(captured)) handle.releasePointerCapture?.(captured);
        if (event.key === 'Escape') actions.cancel(); else actions.commit();
      }
      else { actions.begin(); actions.move(event.key === 'ArrowUp' ? -1 : 1); }
    });
    handle.addEventListener('pointerdown', event => {
      if (pointer !== null || event.isPrimary === false || (event.button !== undefined && event.button !== 0)) return;
      event.preventDefault();
      actions.begin(); pointer = event.pointerId;
      position = {x: event.clientX, y: event.clientY};
      if (win?.requestAnimationFrame) frame = win.requestAnimationFrame(scrollEdge);
      handle.focus({preventScroll: true}); handle.setPointerCapture?.(pointer);
    });
    handle.addEventListener('pointermove', event => {
      if (pointer === null || pointer !== event.pointerId) return;
      event.preventDefault(); position = {x: event.clientX, y: event.clientY};
      actions.locate(event.clientX, event.clientY);
      // A reordered node moves in the DOM; renew capture after the move so touch keeps following it.
      handle.setPointerCapture?.(pointer);
    });
    handle.addEventListener('pointerup', event => {
      if (pointer === null || pointer !== event.pointerId) return;
      pointer = null; stopScroll(); actions.commit();
    });
    handle.addEventListener('pointercancel', event => {
      if (pointer === null || pointer !== event.pointerId) return;
      pointer = null; stopScroll(); actions.cancel();
    });
    handle.addEventListener('lostpointercapture', () => {
      if (pointer !== null && !handle.hasPointerCapture?.(pointer)) { pointer = null; stopScroll(); actions.cancel(); }
    });
  }

  return {searchShortcut, isTyping, isMac, keyHint, createSaver, switchView, splitChange, copyText, cardLayout, wrapWords, drawCard, wireOrderHandle, createOrderMotion};
})();

function setupComparison(section) {
  const document = section.ownerDocument;
  const window = document.defaultView;
  const form = section.querySelector('.wb-query');
  let request = 0;
  let desired = params();
  const routeOf = key => key.slice(0, key.lastIndexOf(':'));
  function updateAddButtons() {
    const menu = new Set([...form.querySelectorAll('.wb-model-picker option')].map(option => routeOf(option.value)));
    const selected = new Set(params().getAll('compare').map(routeOf));
    for (const button of document.querySelectorAll('.wb-add[data-route]')) {
      const route = button.dataset.route;
      const on = selected.has(route);
      const capped = on ? selected.size <= 1 : selected.size >= 4;
      button.hidden = !menu.has(route);
      button.setAttribute('aria-pressed', String(on));
      button.setAttribute('aria-disabled', String(capped));
      button.title = capped ? 'Compare one to four models.' : '';
      button.textContent = on ? 'Comparing' : 'Compare';
    }
  }
  function params(preview) {
    const query = new URLSearchParams();
    query.set('role', form.elements.role.value);
    query.set('count', form.elements.count.value);
    const mode = form.elements.value.value;
    query.set(preview ? 'preview-value' : 'value', preview || mode);
    for (const effort of form.querySelectorAll('.wb-effort-picker')) {
      const model = form.querySelector(`.wb-model-picker[data-col="${effort.dataset.col}"]`);
      const previous = [...model.options].find(option => option.defaultSelected)?.value;
      query.append('compare', model.value !== previous ? model.value : effort.value);
    }
    return query;
  }
  function reset() {
    for (const select of form.querySelectorAll('select')) {
      const previous = [...select.options].find(option => option.defaultSelected);
      if (previous) select.value = previous.value;
    }
    form.elements.value.value = form.elements.value.defaultValue;
  }
  function previewMode(mode) {
    for (const button of form.querySelectorAll('.wb-mode button')) {
      button.setAttribute('aria-pressed', String(button.value === mode));
    }
    form.elements.value.value = mode;
  }
  async function refresh(change) {
    if (change) desired = change;
    const query = new URLSearchParams(desired);
    query.set('fragment', 'compare');
    const mine = ++request;
    const error = form.querySelector('.wb-error');
    error.textContent = '';
    section.setAttribute('aria-busy', 'true');
    try {
      const response = await window.fetch('/?' + query);
      if (!response.ok) throw new Error('Comparison refused');
      const doc = new window.DOMParser().parseFromString(await response.text(), 'text/html');
      if (mine !== request) return;
      const next = doc.querySelector('.wb-query');
      if (!next) throw new Error('Comparison missing');
      const focused = document.activeElement;
      const inForm = form.contains(focused);
      let focusSelector = '';
      if (inForm && focused.dataset.col) {
        const cls = focused.matches('.wb-model-picker') ? 'wb-model-picker' : 'wb-effort-picker';
        focusSelector = `.${cls}[data-col="${focused.dataset.col}"]`;
      } else if (inForm && focused.name === 'preview-value') {
        focusSelector = `.wb-mode [value="${focused.value}"]`;
      } else if (inForm && focused.name) focusSelector = `[name="${focused.name}"]`;
      const expanded = new Set([...form.querySelectorAll('details[open][data-detail]')].map(el => el.dataset.detail));
      for (const detail of next.querySelectorAll('details[data-detail]')) {
        detail.open = expanded.has(detail.dataset.detail);
      }
      form.replaceChildren(...next.childNodes);
      if (focusSelector) (form.querySelector(focusSelector) || form.elements.count).focus({preventScroll: true});
      const details = section.querySelector('.wb-numbers');
      const explanation = details.querySelector('.wb-muted');
      const newExplanation = doc.querySelector('.wb-numbers .wb-muted');
      if (explanation.innerHTML !== newExplanation.innerHTML && !explanation.contains(focused)) {
        const open = explanation.querySelector('details')?.open;
        explanation.replaceChildren(...newExplanation.childNodes);
        if (open && explanation.querySelector('details')) explanation.querySelector('details').open = true;
      }
      updateAddButtons();
      const updated = params(desired.get('preview-value'));
      if (change || desired.get('preview-value')) {
        window.history.replaceState(null, '', '/?' + updated + window.location.hash);
      }
      desired = updated;
    } catch (_) {
      if (mine !== request) return;
      reset();
      previewMode(form.elements.value.defaultValue);
      desired = params();
      error.textContent = change ? 'Comparison not updated. Try again.' : 'Comparison may be out of date.';
    } finally {
      if (mine === request) section.removeAttribute('aria-busy');
    }
  }
  form.addEventListener('change', event => {
    if (event.target.matches('select')) refresh(params());
  });
  form.addEventListener('submit', event => {
    event.preventDefault();
    const preview = event.submitter?.name === 'preview-value' ? event.submitter.value : '';
    if (preview) previewMode(preview);
    refresh(params(preview));
  });
  document.addEventListener('submit', event => {
    if (!(event.submitter?.matches('[name="archive"], [name="restore"]'))) return;
    // These are navigation POSTs; carry the comparison that is on the screen, not the initial one.
    for (const old of event.target.querySelectorAll('input[name^="return-"]')) old.remove();
    for (const [name, value] of params()) {
      const input = document.createElement('input');
      input.type = 'hidden'; input.name = `return-${name}`; input.value = value;
      event.target.append(input);
    }
  });
  document.addEventListener('click', event => {
    const add = event.target.closest('.wb-add[data-route]');
    if (!add || add.getAttribute('aria-disabled') === 'true') return;
    const select = form.querySelector('.wb-model-picker');
    const choice = [...(select?.options || [])].find(option => routeOf(option.value) === add.dataset.route);
    if (!choice) return;
    const query = params();
    let keys = query.getAll('compare');
    const at = keys.findIndex(key => routeOf(key) === add.dataset.route);
    if (at === -1) keys = [...keys, choice.value];
    else keys.splice(at, 1);
    query.delete('compare');
    for (const key of keys) query.append('compare', key);
    query.set('count', String(keys.length));
    refresh(query);
  });
  updateAddButtons();
  return refresh;
}

function boot(document, window) {
  const root = document.documentElement;
  root.classList.add('js');
  const mark = document.querySelector('.product-mark');
  if (mark) {
    let visible = true, hovering = false, touching = false, pointerType;
    let phase = 'idle', elapsed = 0, duration = 0, from = 0;
    let angle = 0, level = 0, pipe = 1, frame = null, lastTime = null;
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');
    const wanted = () => hovering || touching;
    const runnable = () => visible && !document.hidden && !reduced.matches;
    const render = () => {
      mark.dataset.markState = phase;
      mark.style.setProperty('--cf-valve', `${angle * 90}deg`);
      mark.style.setProperty('--cf-left', `${level * 7}px`);
      mark.style.setProperty('--cf-right', `${level * -7}px`);
      mark.style.setProperty('--cf-pipe', pipe);
      const flowing = ['opening', 'travel', 'transfer', 'hold', 'closing'].includes(phase) && angle > 0 && pipe < 1;
      mark.style.setProperty('--cf-flow', flowing ? 1 : 0);
      flowing ? mark.setAttribute('data-flow-active', '') : mark.removeAttribute('data-flow-active');
      pipe === 0 ? mark.setAttribute('data-flow-filled', '') : mark.removeAttribute('data-flow-filled');
      flowing && runnable() ? mark.setAttribute('data-flow-running', '') : mark.removeAttribute('data-flow-running');
      runnable() && wanted() ? mark.setAttribute('data-mark-active', '') : mark.removeAttribute('data-mark-active');
    };
    const begin = next => {
      phase = next; elapsed = 0;
      if (next === 'opening') { from = angle; duration = (1 - angle) * 400; }
      if (next === 'travel') { from = pipe; duration = pipe * 800; }
      if (next === 'transfer') { from = level; duration = (1 - level) * 1200; }
      if (next === 'hold') duration = touching && !hovering ? 600 : Infinity;
      if (next === 'closing') { from = angle; duration = angle * 400; }
      if (next === 'reset') { from = level; duration = level * 2000; }
    };
    const advance = delta => {
      // Consume only visible time. Boundaries can share a frame, never the wrong valve state.
      while (phase !== 'idle' && delta >= 0) {
        const used = Math.min(delta, Math.max(0, duration - elapsed));
        elapsed += used; delta -= used;
        const progress = duration === 0 ? 1 : elapsed / duration;
        if (phase === 'opening') angle = from + (1 - from) * progress;
        if (phase === 'travel') pipe = from * (1 - progress);
        if (phase === 'transfer') level = from + (1 - from) * progress;
        if (phase === 'closing') angle = from * (1 - progress);
        if (phase === 'reset') level = from * (1 - progress);
        if (elapsed < duration) break;
        if (phase === 'opening') begin(level === 1 ? 'hold' : pipe === 0 ? 'transfer' : 'travel');
        else if (phase === 'travel') begin('transfer');
        else if (phase === 'transfer') begin('hold');
        else if (phase === 'hold') { touching = false; begin('closing'); }
        else if (phase === 'closing') begin('reset');
        else { phase = 'idle'; pipe = 1; }
      }
      render();
    };
    const moving = () => phase !== 'idle' && !(phase === 'hold' && duration === Infinity);
    const tick = time => {
      frame = null;
      advance(lastTime === null ? 0 : Math.max(0, time - lastTime));
      lastTime = time;
      if (runnable() && moving()) frame = window.requestAnimationFrame(tick);
      else lastTime = null;
    };
    const sync = () => {
      if (reduced.matches) {
        touching = false; phase = 'idle'; angle = level = 0; pipe = 1;
      } else if (wanted()) {
        if (phase === 'idle' || phase === 'closing' || phase === 'reset') begin('opening');
        else if (phase === 'hold') {
          const holdDuration = hovering ? Infinity : 600;
          // A finite touch hold starts now; prior indefinite hover time cannot pay for it.
          if (holdDuration !== duration) elapsed = 0;
          duration = holdDuration;
        }
      } else if (!['idle', 'closing', 'reset'].includes(phase)) begin('closing');
      if (!runnable() && frame !== null) {
        window.cancelAnimationFrame(frame); frame = null; lastTime = null;
      }
      render();
      if (runnable() && moving() && frame === null) frame = window.requestAnimationFrame(tick);
    };
    mark.addEventListener('pointerenter', event => {
      if (event.pointerType !== 'touch') { hovering = true; sync(); }
    });
    mark.addEventListener('pointerleave', event => {
      if (event.pointerType !== 'touch') { hovering = false; sync(); }
    });
    mark.addEventListener('pointerdown', event => { pointerType = event.pointerType; });
    mark.addEventListener('click', event => {
      const tapped = (event.pointerType || pointerType) === 'touch';
      pointerType = undefined;
      if (!tapped) return;
      event.preventDefault(); touching = !touching; sync();
    });
    if (window.IntersectionObserver) new window.IntersectionObserver(entries => {
      visible = entries[0].isIntersecting; sync();
    }).observe(mark);
    document.addEventListener('visibilitychange', sync);
    reduced.addEventListener('change', sync);
    sync();
  }

  // ---- light and dark: the icon shows the choice (system, light, dark), never the resolution ----
  const toggle = document.querySelector('[data-theme-toggle]');
  const themes = ['system', 'light', 'dark'];
  let choice = 'system';
  try { choice = window.localStorage.getItem('crossfeed-theme') || choice; } catch (_) {}
  if (!themes.includes(choice)) choice = 'system';
  const themeSelect = document.querySelector('[data-theme-choice]');
  function theme() {
    if (themeSelect) themeSelect.value = choice;
    root.dataset.themeChoice = choice;
    if (toggle) {
      toggle.setAttribute('aria-label', `Theme: ${choice}. Switch to ${themes[(themes.indexOf(choice) + 1) % 3]}`);
      toggle.setAttribute('aria-pressed', String(choice === 'dark'));
    }
  }
  themeSelect?.addEventListener('change', () => {
    if (!themes.includes(themeSelect.value)) return;
    choice = themeSelect.value; theme();
    try { window.localStorage.setItem('crossfeed-theme', choice); } catch (_) {}
  });
  theme();
  toggle?.addEventListener('click', () => {
    choice = themes[(themes.indexOf(choice) + 1) % 3];
    theme();
    try { window.localStorage.setItem('crossfeed-theme', choice); } catch (_) {}
  });

  // A native disclosure works without JS; remember only this browser's presentation choice.
  for (const details of document.querySelectorAll('details.allowances')) {
    const key = `crossfeed-disclosure:${details.id}`;
    try {
      const saved = window.localStorage.getItem(key);
      if (saved !== null) details.open = saved === 'open';
    } catch (_) {}
    details.addEventListener('toggle', () => {
      try { window.localStorage.setItem(key, details.open ? 'open' : 'closed'); } catch (_) {}
    });
  }

  // ---- search: the lens, "/" and Cmd-K / Ctrl-K; Esc closes and gives focus back ----
  const lens = document.querySelector('.find-lens');
  const panel = document.querySelector('#find');
  const input = document.querySelector('#global-search-input');
  const results = document.querySelector('#search-results');
  const searchStatus = document.querySelector('.search-status');
  const hint = document.querySelector('.key-hint');
  if (hint) hint.textContent = Crossfeed.keyHint(window.navigator);
  let returnFocus = null;
  function reveal(target) {
    target.closest('[data-tile]')?.dispatchEvent(new Event('crossfeed:reveal', {bubbles: true}));
    for (let parent = target.parentElement; parent; parent = parent.parentElement) {
      if (parent.matches('details')) parent.open = true;
    }
    target.scrollIntoView({block: 'center'});
    target.focus({preventScroll: true});
  }
  function haystack(el) {
    const provider = el.closest('.pool');
    return [el.dataset.searchLabel, el.dataset.model || '', provider && provider !== el ? provider.dataset.searchLabel : '']
      .join(' ').toLowerCase();
  }
  function search() {
    results.replaceChildren();
    const words = input.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
    const matches = words.length ? [...document.querySelectorAll('[data-search-label]')]
      .filter(el => words.every(word => haystack(el).includes(word))) : [];
    for (const target of matches) {
      const li = document.createElement('li');
      const link = document.createElement('a');
      const provider = target.closest('.pool');
      link.href = `#${target.id}`;
      link.textContent = target.dataset.searchLabel + (provider && provider !== target ? ` · ${provider.dataset.searchLabel}` : '');
      link.addEventListener('click', event => {
        event.preventDefault();
        closeSearch(false);
        reveal(target);
      });
      li.append(link); results.append(li);
    }
    searchStatus.textContent = !words.length ? 'Find a provider or model, older models included.' :
      matches.length ? `${matches.length} result${matches.length === 1 ? '' : 's'}` : 'No results. Try another name or a shorter search.';
  }
  function openSearch() {
    if (!panel) return;
    closeSettings();
    if (panel.hidden) returnFocus = document.activeElement && document.activeElement !== document.body ? document.activeElement : lens;
    panel.hidden = false; lens.setAttribute('aria-expanded', 'true');
    search(); input.focus(); input.select?.();
  }
  function closeSearch(restore = true) {
    if (!panel || panel.hidden) return;
    panel.hidden = true; lens.setAttribute('aria-expanded', 'false');
    if (restore) (returnFocus || lens).focus();
    returnFocus = null;
  }
  // Settings is a non-modal panel; the link remains a working fallback without JS.
  const settingsToggle = document.querySelector('.settings-toggle');
  const settingsPanel = document.querySelector('#settings-panel');
  const settingsCap = settingsPanel?.querySelector('[data-settings-cap]');
  let capLoaded = false;
  function openSettings() {
    if (!settingsPanel) return;
    closeSearch(false);
    settingsPanel.hidden = false;
    settingsToggle.setAttribute('aria-expanded', 'true');
    if (settingsCap && !capLoaded) {
      capLoaded = true;
      window.fetch('/settings?cap=1', {headers: {Accept: 'application/json'}})
        .then(response => { if (!response.ok) throw new Error('Cap unavailable'); return response.json(); })
        .then(result => { settingsCap.textContent = result.cap; })
        .catch(() => { settingsCap.textContent = 'Unavailable, the live cap could not be read.'; capLoaded = false; });
    }
    settingsPanel.querySelector('select, input:not([type="hidden"]), button, a')?.focus();
  }
  function closeSettings(restore = true) {
    if (!settingsPanel || settingsPanel.hidden) return;
    settingsPanel.hidden = true;
    settingsToggle.setAttribute('aria-expanded', 'false');
    if (restore) settingsToggle.focus();
  }
  if (settingsToggle && settingsPanel) {
    settingsToggle.setAttribute('role', 'button');
    settingsToggle.addEventListener('click', event => {
      event.preventDefault();
      settingsPanel.hidden ? openSettings() : closeSettings();
    });
    settingsToggle.addEventListener('keydown', event => {
      if (event.key === ' ') { event.preventDefault(); settingsToggle.click(); }
    });
    if (window.location.hash === '#settings') openSettings();
  }
  lens?.addEventListener('click', () => (panel.hidden ? openSearch() : closeSearch()));
  input?.addEventListener('input', search);
  input?.addEventListener('keydown', event => {
    if (event.key === 'Enter' || event.key === 'ArrowDown') { event.preventDefault(); results.querySelector('a')?.focus(); }
  });
  results?.addEventListener('keydown', event => {
    const links = [...results.querySelectorAll('a')], at = links.indexOf(document.activeElement);
    if (at < 0 || !['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return;
    event.preventDefault();
    if (event.key === 'ArrowUp' && at === 0) { input.focus(); return; }
    const next = event.key === 'Home' ? 0 : event.key === 'End' ? links.length - 1 :
      Math.max(0, Math.min(links.length - 1, at + (event.key === 'ArrowDown' ? 1 : -1)));
    links[next].focus();
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && settingsPanel && !settingsPanel.hidden) { event.preventDefault(); closeSettings(); return; }
    if (event.key === 'Escape' && panel && !panel.hidden) { event.preventDefault(); closeSearch(); return; }
    if (lens && Crossfeed.searchShortcut(event)) { event.preventDefault(); openSearch(); }
  });
  document.addEventListener('click', event => {
    if (settingsPanel && !settingsPanel.hidden && !event.target.closest('.settings-panel, .settings-toggle')) closeSettings(false);
    if (panel && !panel.hidden && !event.target.closest('.find-panel, .find-lens')) closeSearch(false);
  });
  const workbench = document.querySelector('.wb');
  const compare = workbench?.querySelector('.wb-query') ? setupComparison(workbench) : null;
  if (window.location.hash) {
    const target = document.getElementById(window.location.hash.slice(1));
    if (workbench && target?.matches('details.pick, details.wb-archived')) {
      target.open = true;
      target.querySelector('summary')?.focus();
    }
    if (target?.id === 'provider-setup') {
      const tools = target.closest('details'); if (tools) tools.open = true;
      const details = target.querySelector('details'); if (details) details.open = true;
      target.scrollIntoView({block: 'start'});
    }
    if (target?.matches('[data-search-label]')) reveal(target);
  }

  // Model links work under the console's strict script-src policy: no inline page script.
  function revealModel(hash = window.location.hash) {
    if (!hash.startsWith('#model-')) return;
    let id;
    try { id = decodeURIComponent(hash.slice(1)); } catch (_) { return; }
    const target = document.getElementById(id);
    const drawer = target?.querySelector('details.model-disclosure');
    if (!drawer && !(workbench && target?.matches('.wb-model'))) return;
    if (drawer) drawer.open = true;
    for (let parent = target.parentElement; parent; parent = parent.parentElement) {
      if (parent.matches('details')) parent.open = true;
    }
    target.scrollIntoView({block: 'start'});
  }
  window.addEventListener('hashchange', () => revealModel());
  document.addEventListener('click', event => {
    const href = event.target.closest('a')?.getAttribute('href');
    if (href?.startsWith('#model-')) revealModel(href);
  });
  revealModel();

  // ---- changes: level, model choice, quota refresh ----
  // One line of feedback, shown at the foot of the screen wherever the page is scrolled, then gone.
  const status = document.querySelector('.save-status');
  let sayTimer = 0;
  const say = text => {
    if (!status) return;
    window.clearTimeout(sayTimer);
    if (!text) { status.classList.remove('shown'); return; }
    status.textContent = text;
    status.classList.add('shown');
    sayTimer = window.setTimeout(() => status.classList.remove('shown'), 3200);
  };
  const confirmed = new Map();   // key -> the server's last word, for putting a failed save back
  const briefToggle = document.querySelector('.brief-toggle');
  const briefText = document.querySelector('.agents pre');
  let briefCompact = briefText?.textContent || '';
  let briefFull = document.querySelector('.brief-full')?.textContent || briefCompact;
  let fullShown = false;
  briefToggle?.addEventListener('click', () => {
    fullShown = !fullShown;
    briefText.textContent = fullShown ? briefFull : briefCompact;
    briefToggle.textContent = fullShown ? 'Show compact' : 'Show full';
    briefToggle.setAttribute('aria-expanded', String(fullShown));
  });
  const orderState = document.querySelector('.order-state');
  const clone = value => JSON.parse(JSON.stringify(value));
  let order = orderState ? JSON.parse(orderState.dataset.order) : null;
  let confirmedOrder = order && clone(order);
  let orderDraft = null;
  const motion = Crossfeed.createOrderMotion(document, window);
  let dropTarget = null;
  function clearDrop() {
    dropTarget?.classList.remove('drop-before'); dropTarget?.classList.remove('drop-after'); dropTarget = null;
  }
  function finishDraft() {
    orderDraft?.handle.closest('.opt, .pool')?.classList.remove('ordering');
    clearDrop(); orderDraft = null;
  }
  const originalGroups = new Map([...document.querySelectorAll('.opt')].map(row => [row, row.parentElement]));
  function applyOrder(animate = true) {
    if (!order) return;
    const mutate = () => {
      const focused = document.activeElement;
      const poolList = document.querySelector('.pools');
      const moved = new Set();
      for (const key of order.ranks.pools[order.sort.pools]) {
        const row = document.getElementById(`pool-${key}`);
        const provider = row?.closest('[data-pool-members]') || row;
        if (provider && poolList && !moved.has(provider)) {
          poolList.append(provider); moved.add(provider);
        }
      }
      for (const [pool, ranking] of Object.entries(order.ranks.models)) {
        const pick = picks.get(pool);
        if (!pick) continue;
        for (const key of ranking[order.sort.models[pool]]) {
          const row = [...pick.querySelectorAll('.opt')].find(row => row.dataset.model === key);
          if (row) originalGroups.get(row).append(row);
        }
        for (const older of pick.querySelectorAll('details.older')) older.hidden = !older.querySelector('.opt');
      }
      for (const select of document.querySelectorAll('[data-sort]')) {
        select.value = select.dataset.sort === 'pools' ? order.sort.pools : order.sort.models[select.dataset.pool];
      }
      if (focused && focused !== document.body) focused.focus({preventScroll: true});
    };
    if (animate) motion.change(mutate); else mutate();
  }
  const picks = new Map([...document.querySelectorAll('.pick')].map(pick => [pick.dataset.pool, pick]));
  const switchesOf = pick => [...pick.querySelectorAll('.sw')];
  const onOf = pick => switchesOf(pick).filter(sw => sw.getAttribute('aria-checked') === 'true')
    .map(sw => sw.dataset.key || Crossfeed.splitChange(sw.value)[0]);
  for (const [pool, pick] of picks) confirmed.set(`model:${pool}`, onOf(pick));
  for (const form of document.querySelectorAll('.lv')) {
    confirmed.set(`level:${form.querySelector('[name=pool]').value}`, form.querySelector('.stop.on')?.value || 'mixed');
  }

  function showSwitch(button, on, next) {
    button.setAttribute('aria-checked', String(on));
    button.setAttribute('value', next);
    button.querySelector('.st').textContent = on ? 'On' : 'Off';
  }
  const levelRow = pool => document.getElementById(`provider-${pool}`) || document.getElementById(`pool-${pool}`);
  function showLevel(pool, level, means) {
    const row = levelRow(pool);
    const form = row?.querySelector('.lv');
    if (!row || !form) return;
    const stops = [...form.querySelectorAll('.stop')];
    const index = stops.findIndex(button => button.value === level);
    const toggle = row.querySelector('.wb-pool-switch button');
    if (toggle) {
      const on = level !== 'off';
      showSwitch(toggle, on, on ? 'off' : 'normal');
    }
    const caption = row.querySelector('.wb-level');
    if (caption) caption.textContent = index >= 0 ? stops[index].getAttribute('aria-label') : 'Mixed';
    row.className = row.className.replace(/\blvl-\S+/g, `lvl-${level}`);
    form.className = `lv at-${index >= 0 ? index : 'mixed'} is-${level}`;
    for (const [i, button] of stops.entries()) {
      const selected = i === index;
      button.classList.toggle('on', selected);
      button.setAttribute('aria-checked', String(selected));
      button.tabIndex = (selected || (index < 0 && i === 0)) ? 0 : -1;
    }
    const meaning = index < 0 ? (means || form.dataset.mixedMeaning) :
      (workbench ? stops[index].title : means ?? stops[index].title);
    if (meaning) row.querySelector('.means').textContent = meaning;
  }
  function showModels(pool, on, told) {
    const pick = picks.get(pool);
    if (!pick) return;
    if (workbench) {
      for (const sw of pick.querySelectorAll('button[name="switch"]:not(:disabled)')) {
        const [model] = Crossfeed.splitChange(sw.value);
        const isOn = on.includes(model);
        showSwitch(sw, isOn, `${model}=${isOn ? 'off' : 'on'}`);
      }
      return;
    }
    const models = [];
    const every = [];
    for (const sw of switchesOf(pick)) {
      const isOn = on.includes(sw.dataset.key);
      const model = sw.dataset.key;
      sw.setAttribute('aria-checked', String(isOn));
      sw.setAttribute('value', `${model}=${isOn ? 'off' : 'on'}`);
      sw.querySelector('.st').textContent = isOn ? 'On' : 'Off';
      sw.closest('.opt').className = sw.closest('.opt').className.replace(/ (on|off)\b/g, '') + (isOn ? ' on' : ' off');
      for (const badge of sw.closest('.opt').querySelectorAll('.older-active, .older-active-note')) badge.hidden = !isOn;
      if (!sw.closest('.opt').classList.contains('older')) {   // an older model is never counted, even in a flat sorted list
        every.push(isOn);
        models.push({name: sw.dataset.name, on: isOn});
      }
    }
    // The server's words when it has spoken, else the same words built here from the page.
    const d = pick.dataset;
    const view = told || Crossfeed.switchView(models, {empty: d.noteEmpty, only: d.noteOnly, all: d.noteAll,
      some: d.noteSome, one: d.noteOne, none: d.noteNone});
    const now = pick.querySelector('.now');
    now.className = `now ${view.state}`;
    now.querySelector('.v').textContent = view.label;
    now.querySelector('.n').textContent = view.note;
    const allOn = pick.querySelector('.all-on');
    if (allOn) allOn.hidden = every.every(Boolean);
    for (const older of pick.querySelectorAll('details.older')) {
      const all = older.querySelectorAll('.sw');
      const rows = [...all].filter(sw => sw.getAttribute('aria-checked') === 'true').length;
      const count = older.querySelector('.count');
      if (count) count.textContent = String(older.querySelectorAll('.opt').length) + (all.length && rows < all.length ? ` · ${rows} on` : '');
      const active = [...older.querySelectorAll('.opt')].some(row => row.querySelector('.older-active') &&
        row.querySelector('.sw')?.getAttribute('aria-checked') === 'true');
      for (const badge of older.querySelectorAll('.older-active-summary, .older-active-summary-note')) badge.hidden = !active;
    }
  }
  function update(data, skip = () => false) {
    const agySummary = document.querySelector('.allowance-summary');
    if (agySummary && data.agy_summary !== undefined) agySummary.textContent = data.agy_summary;
    function updateLevel(id, record) {
      // Remember server-confirmed state, even when a newer click is still in flight.
      confirmed.set(`level:${id}`, record.level);
      if (!skip(`level:${id}`)) showLevel(id, record.level, record.means);
      const row = levelRow(id);
      const slider = row?.querySelector('.lv');
      if (!slider) return;
      const actor = row.querySelector('.level-actor');
      const attribution = workbench ? record.wallet_control_actor : record.control_actor;
      if (actor && attribution !== undefined) actor.textContent = attribution;
      if (record.control_actor_kind !== undefined) slider.dataset.levelActor = record.control_actor_kind;
    }
    if (workbench) for (const subscription of data.subscriptions || []) {
      if (document.getElementById(`provider-${subscription.id}`)?.querySelector('.lv')) updateLevel(subscription.id, subscription);
    }
    for (const pool of data.pools || []) {
      const row = document.getElementById(`pool-${pool.pool}`);
      if (row === levelRow(pool.pool)) updateLevel(pool.pool, pool);
      const gauge = row?.querySelector('.gauge');
      const markup = workbench ? pool.wallet_gauge : pool.gauge;
      if (gauge && markup !== undefined && (!workbench || gauge.dataset.markup !== markup)) {
        if (workbench) {
          const open = gauge.querySelector('.pro-note')?.open;
          gauge.dataset.markup = markup;
          gauge.innerHTML = markup;
          if (open && gauge.querySelector('.pro-note')) gauge.querySelector('.pro-note').open = true;
        } else gauge.innerHTML = markup;
      }
      const extras = workbench && row?.querySelector('.wallet-extras');
      if (extras && pool.wallet_extras !== undefined && extras.dataset.markup !== pool.wallet_extras && !extras.contains(document.activeElement)) {
        const open = extras.querySelector('details')?.open;
        extras.dataset.markup = pool.wallet_extras;
        extras.innerHTML = pool.wallet_extras;
        if (open && extras.querySelector('details')) extras.querySelector('details').open = true;
      }
      if (row && !skip(`model:${pool.pool}`) && pool.model_actors) {
        for (const option of row.querySelectorAll('[data-model]')) {
          const actor = option.querySelector('.model-actor');
          if (actor && pool.model_actors[option.dataset.model] !== undefined)
            actor.textContent = pool.model_actors[option.dataset.model];
        }
      }
      if (pool.on !== undefined) {
        confirmed.set(`model:${pool.pool}`, pool.on);
        if (!skip(`model:${pool.pool}`)) showModels(pool.pool, pool.on, pool.label === undefined ? undefined : pool);
      }
    }
    if (data.brief !== undefined) briefCompact = data.brief;
    if (data.brief_full !== undefined) briefFull = data.brief_full;
    if (briefText && data.brief !== undefined) briefText.textContent = fullShown ? briefFull : briefCompact;
    if (!workbench && data.console_order !== undefined) {
      confirmedOrder = clone(data.console_order);
      if (!orderDraft && !skip('order')) { order = clone(confirmedOrder); applyOrder(); }
    }
    const stamp = document.querySelector('.stamp');
    if (stamp && data.stamp !== undefined) stamp.textContent = workbench ? (data.wallet_stamp ?? data.stamp) : data.stamp;
  }

  async function post(url, body) {
    const response = await window.fetch(url, {method: 'POST', headers: {Accept: 'application/json'}, body});
    if (!response.ok) throw new Error(`save failed: ${response.status}`);
    return response.json();
  }
  const saver = Crossfeed.createSaver({
    send: ({url, body}) => post(url, body),
    onConfirmed: (data, key) => {
      update(data, other => saver.pending(other));
      if (!saver.busy()) compare?.();
      if (!saver.busy() && (!workbench || key === 'order')) say(key === 'order' ? 'Saved this page’s order.' : key.startsWith('model:') ? 'Saved. The next task uses these models.' : 'Saved. Routing uses this setting now.');
    },
    onFailed: (key, newer) => {
      if (!newer) {
        const [kind, pool] = key.split(/:(.*)/s);
        if (key === 'order') { order = clone(confirmedOrder); finishDraft(); applyOrder(); }
        else if (kind === 'level') showLevel(pool, confirmed.get(key));
        else showModels(pool, confirmed.get(key));
      }
      if (!workbench || key === 'order') say('Could not save that change, so the page shows the setting that is still in force. Try again.');
    },
  });

  function saveOrder() {
    const body = new URLSearchParams({t: orderState.dataset.token,
      order: JSON.stringify({pools: order.pools, models: order.models, sort: order.sort})});
    saver.save('order', {url: '/order', body});
  }
  function cancelOrder() {
    if (!orderDraft) return;
    order = orderDraft.before; applyOrder(); finishDraft(); say('Order change cancelled.');
  }
  for (const select of document.querySelectorAll('[data-sort]')) {
    select.addEventListener('change', () => {
      const value = select.value;
      cancelOrder();
      if (select.dataset.sort === 'pools') order.sort.pools = value;
      else { order.sort.models[select.dataset.pool] = value; order.flat ||= {}; order.flat[select.dataset.pool] = true; }
      applyOrder(); saveOrder();
    });
  }
  for (const handle of document.querySelectorAll('.order-handle')) {
    const row = handle.closest('.opt') || handle.closest('.pool');
    const isModel = row.matches('.opt');
    const pool = row.closest('.pool').dataset.pool;
    const keyOf = item => isModel ? item.dataset.model : item.dataset.pool;
    const membersOf = item => item.dataset.poolMembers ? JSON.parse(item.dataset.poolMembers) : [keyOf(item)];
    function begin() {
      if (orderDraft?.handle === handle) return;
      cancelOrder();
      orderDraft = {handle, before: clone(order), dirty: false};
      row.classList.add('ordering');
    }
    function move(step) {
      if (orderDraft?.handle !== handle) return;
      const siblings = [...row.parentElement.children].filter(item => item.matches(isModel ? '.opt' : '.pool'));
      const at = siblings.indexOf(row), next = Math.max(0, Math.min(siblings.length - 1, at + step));
      if (at === next) return;
      const reordered = [...siblings]; reordered.splice(at, 1); reordered.splice(next, 0, row);
      if (isModel) {
        order.flat ||= {}; order.flat[pool] = true;
        const keys = new Set(siblings.map(keyOf));
        const changed = reordered.map(keyOf);
        order.models[pool] = order.ranks.models[pool][order.sort.models[pool]].map(key => keys.has(key) ? changed.shift() : key);
        order.ranks.models[pool].your = [...order.models[pool]]; order.sort.models[pool] = 'your';
      } else {
        order.pools = reordered.flatMap(membersOf); order.ranks.pools.your = [...order.pools]; order.sort.pools = 'your';
      }
      orderDraft.dirty = true; applyOrder(); handle.focus({preventScroll: true});
      say(`${row.dataset.searchLabel} moved to ${next + 1} of ${siblings.length}. Enter saves; Escape cancels.`);
    }
    Crossfeed.wireOrderHandle(handle, {
      begin, move,
      commit() {
        if (orderDraft?.handle !== handle) return;
        const dirty = orderDraft.dirty; finishDraft();
        if (dirty) saveOrder();
      },
      cancel: cancelOrder,
      locate(x, y) {
        if (orderDraft?.handle !== handle) return;
        const scrollX = window.scrollX || 0, scrollY = window.scrollY || 0;
        if (orderDraft?.pointerX === x && orderDraft?.pointerY === y &&
            orderDraft.pointerScrollX === scrollX && orderDraft.pointerScrollY === scrollY) return;
        if (orderDraft) {
          orderDraft.pointerX = x; orderDraft.pointerY = y;
          orderDraft.pointerScrollX = scrollX; orderDraft.pointerScrollY = scrollY;
        }
        const siblings = [...row.parentElement.children].filter(item => item.matches(isModel ? '.opt' : '.pool'));
        const target = motion.targetAt(siblings, x, y)?.closest(isModel ? '.opt' : '.pool');
        if (target === row) return;
        clearDrop();
        if (!target || target.parentElement !== row.parentElement) return;
        const direction = siblings.indexOf(target) > siblings.indexOf(row) ? 1 : -1;
        const rect = motion.rect(target);
        if ((direction > 0 && y >= rect.top + rect.height / 2) || (direction < 0 && y <= rect.top + rect.height / 2)) {
          dropTarget = target; target.classList.add(direction > 0 ? 'drop-after' : 'drop-before');
          move(siblings.indexOf(target) - siblings.indexOf(row));
        }
      },
    });
  }
  applyOrder(false);

  const providerForm = document.querySelector('.provider-form');
  const providerHelp = {
    'openai-compatible': 'Any OpenAI-compatible API, including local model servers. Use its API URL and key reference.',
    'openrouter': 'Choose paid or free text models from the OpenRouter catalog. Set a daily budget before enabling paid calls.',
    'crossfeed-chat': 'Use saved ChatGPT workers through your local Crossfeed Chat gateway. Text only; Pro answers can take minutes.',
    'codex': 'Uses Codex’s own sign-in on this computer. Enter the native model IDs you want.',
    'claude': 'Uses Claude’s own sign-in on this computer. Enter the native model IDs you want.',
    'agy': 'Uses Antigravity’s own sign-in on this computer. Enter the native model IDs you want.',
    'opencode': 'Uses OpenCode’s own sign-in on this computer. Enter provider/model IDs.',
    'copilot': 'Uses Copilot’s own sign-in on this computer. Auto is the supported selector.',
  };
  function providerType(changed = false) {
    if (!providerForm) return;
    const kind = providerForm.elements.kind.value;
    const cli = ['codex', 'claude', 'agy', 'opencode', 'copilot'].includes(kind);
    const visible = {connection: !cli, budget: ['openai-compatible', 'openrouter'].includes(kind), relay: kind === 'crossfeed-chat'};
    for (const section of providerForm.querySelectorAll('[data-provider-section]')) {
      section.hidden = !visible[section.dataset.providerSection];
      section.querySelectorAll('input, textarea').forEach(input => { input.disabled = section.hidden; });
    }
    document.querySelector('#provider-type-help').textContent = providerHelp[kind];
    providerForm.elements.base_url.required = !cli;
    providerForm.elements.acceptance.required = kind === 'crossfeed-chat';
    providerForm.elements.base_url.readOnly = kind === 'openrouter';
    if (changed) {
      providerForm.elements.key.value = '';
      providerForm.elements.credential_ref.value = '';
      providerForm.elements.daily_cap.value = '0';
      providerForm.elements.base_url.value = kind === 'openrouter' ? 'https://openrouter.ai/api/v1' : '';
      providerForm.elements.models.value = kind === 'copilot' ? 'auto' : '';
      providerForm.elements.models.setCustomValidity('');
      providerForm.elements.models.oninput = null;
      providerForm.querySelector('.provider-discovery').hidden = true;
      providerForm.querySelector('.provider-model-filter').value = '';
      providerForm.querySelectorAll('.provider-model-list label').forEach(row => row.remove());
      providerForm.querySelector('.provider-result').textContent = '';
    }
  }
  providerForm?.elements.kind.addEventListener('change', () => providerType(true));
  providerType();
  providerForm?.querySelector('.provider-model-filter').addEventListener('input', event => {
    const query = event.target.value.trim().toLowerCase();
    providerForm.querySelectorAll('.provider-model-list label').forEach(row => {
      row.hidden = !row.textContent.toLowerCase().includes(query);
    });
  });
  function showProviderModels(models) {
    const list = providerForm.querySelector('.provider-model-list');
    list.querySelectorAll('label').forEach(row => row.remove());
    const selected = new Set(providerForm.elements.models.value.split(/[,\r\n]+/).map(id => id.trim()).filter(Boolean));
    const count = providerForm.querySelector('.provider-model-count');
    const update = () => {
      const checked = [...list.querySelectorAll('input:checked')].map(input => input.value);
      providerForm.elements.models.value = checked.join('\n');
      providerForm.elements.models.setCustomValidity(checked.length > 200 ? 'Choose up to 200 models.' : '');
      count.textContent = `${models.length} available · ${checked.length} selected (up to 200)`;
    };
    for (const model of models) {
      const row = document.createElement('label');
      const input = document.createElement('input');
      input.type = 'checkbox'; input.value = model; input.checked = selected.has(model);
      input.addEventListener('change', update);
      const name = document.createElement('span');
      name.setAttribute('translate', 'no'); name.textContent = model;
      row.append(input, name); list.append(row);
    }
    providerForm.elements.models.oninput = () => {
      const ids = new Set(providerForm.elements.models.value.split(/[,\r\n]+/).map(id => id.trim()).filter(Boolean));
      providerForm.elements.models.setCustomValidity(ids.size > 200 ? 'Choose up to 200 models.' : '');
      list.querySelectorAll('input').forEach(input => { input.checked = ids.has(input.value); });
      count.textContent = `${models.length} available · ${list.querySelectorAll('input:checked').length} selected (up to 200)`;
    };
    providerForm.querySelector('.provider-discovery').hidden = false;
    providerForm.querySelector('.provider-model-filter').value = '';
    update();
  }

  // Add a key: the value goes to the secret store and is cleared from the field at once; it is never shown again.
  document.addEventListener('submit', async event => {
    const form = event.target;
    if (!form.matches('.secret-form')) return;
    event.preventDefault();
    const output = form.querySelector('.secret-result');
    const body = new URLSearchParams(new FormData(form));
    body.set('t', document.querySelector('input[name="t"]')?.value || '');
    const field = form.elements.value, button = form.querySelector('button');
    field.value = ''; field.disabled = true; button.disabled = true;
    output.dataset.error = 'false'; output.textContent = 'Saving…';
    try {
      const response = await window.fetch('/secret', {method: 'POST', headers: {Accept: 'application/json'}, body});
      const result = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(result.error || 'The key was not saved. Reload the page and try again.');
      output.textContent = result.message;
    } catch (error) {
      output.dataset.error = 'true';
      output.textContent = error.message || 'Could not connect. Check the server and try again.';
    } finally {
      field.disabled = false; button.disabled = false;
    }
  });

  document.addEventListener('submit', async event => {
    const form = event.target;
    if (!form.matches('.provider-form, .provider-remove')) return;
    event.preventDefault();
    const action = event.submitter?.getAttribute('formaction') || form.getAttribute('action');
    const body = new URLSearchParams(new FormData(form));
    if (action.endsWith('/probe') && !['codex', 'claude', 'agy', 'opencode', 'copilot'].includes(body.get('kind'))) body.delete('models');
    const output = form.querySelector('.provider-result') || document.querySelector('.save-status');
    const buttons = [...form.querySelectorAll('button, input:not(:disabled), select:not(:disabled), textarea:not(:disabled)')];
    buttons.forEach(button => { button.disabled = true; });
    output.dataset.error = 'false';
    output.textContent = action.endsWith('/probe') ? 'Checking connection…' : 'Saving…';
    try {
      const response = await window.fetch(action, {method: 'POST', headers: {Accept: 'application/json'}, body});
      const result = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(result.error || 'The request was refused. Reload the page and try again.');
      output.textContent = result.message;
      if (action.endsWith('/probe')) {
        if (result.models?.length) showProviderModels(result.models);
        else output.textContent += ' Enter the model IDs you want to add.';
      } else if (action.endsWith('/remove')) {
        form.closest('li').remove();
        if (workbench && result.snapshot) {
          const pools = new Map(result.snapshot.pools.map(pool => [pool.pool, pool]));
          for (const row of document.querySelectorAll('.wb-pool-control')) {
            if (row.dataset.poolMembers) continue;
            const pool = pools.get(row.dataset.pool);
            if (!pool) row.remove();
            else {
              for (const item of row.querySelectorAll('.wb-model')) {
                if (!Object.hasOwn(pool.model_actors, item.dataset.model)) item.remove();
              }
              const count = row.querySelectorAll('.wb-model').length;
              const inventory = row.querySelector('.wb-inventory');
              if (inventory) inventory.textContent = `${count} model ${count === 1 ? 'entry' : 'entries'}`;
            }
          }
          update(result.snapshot, key => saver.pending(key));
          compare?.();
        }
        say(result.message);
      } else {
        if (form.elements.key) form.elements.key.value = '';
        window.location.reload(); // An added provider can introduce new cards, models and settings.
      }
    } catch (error) {
      output.dataset.error = 'true';
      output.textContent = error.message || 'Could not connect. Check the server and try again.';
    } finally {
      buttons.forEach(button => { button.disabled = false; });
    }
  });

  document.addEventListener('submit', async event => {
    const form = event.target;
    if (event.submitter?.matches('[name="archive"], [name="restore"]')) return;
    if (!form.matches('.lv, .choose, .quota-refresh, .wb-pool-switch, .wb-models, [action="/settings/pro"]')) return;
    event.preventDefault();
    const body = new URLSearchParams(new FormData(form));
    const {submitter} = event;
    if (submitter?.name) body.set(submitter.name, submitter.value);
    if (form.matches('[action="/settings/pro"]')) {
      if (form.getAttribute('aria-busy') === 'true') return;
      const input = form.querySelector('input[name="allowance"]');
      const output = form.querySelector('.wb-error');
      const revision = saver.revision;
      form.setAttribute('aria-busy', 'true');
      output.dataset.error = 'false';
      output.textContent = 'Saving…';
      try {
        const data = await post(form.action, body);
        input.defaultValue = String(data.allowance);
        if (input.value === body.get('allowance')) input.value = input.defaultValue;
        if (workbench && revision === saver.revision && !saver.busy()) update(data);
        compare?.();
        output.textContent = 'Saved.';
      } catch (_) {
        if (input.value === body.get('allowance')) input.value = input.defaultValue;
        output.dataset.error = 'true';
        output.textContent = 'Not saved. Try again.';
      } finally {
        form.removeAttribute('aria-busy');
      }
      return;
    }
    const output = (submitter?.closest('.wb-model') || form.closest('.wb-pool-control'))?.querySelector('.wb-error');
    const save = async key => {
      if (output) output.textContent = '';
      if (!await saver.save(key, {url: form.action, body}) && output && !saver.pending(key)) {
        output.textContent = 'Not saved. Try again.';
      }
    };
    if (form.matches('.lv, .wb-pool-switch')) {
      const pool = body.get('pool'), level = body.get('level');
      showLevel(pool, level);   // at once; the server's answer brings the matching words
      say('');
      await save(`level:${pool}`);
      return;
    }
    if (form.matches('.choose, .wb-models')) {
      const pool = body.get('pool');
      const pick = picks.get(pool);
      const on = new Set(onOf(pick));
      const change = body.get('switch');
      if (change) {
        const [model, state] = Crossfeed.splitChange(change);
        if (state === 'on') on.add(model); else on.delete(model);
      } else if (body.get('model') === 'auto') {
        for (const sw of switchesOf(pick)) if (!sw.closest('.opt').classList.contains('older')) on.add(sw.dataset.key);
      }
      showModels(pool, [...on]);
      say('');
      await save(`model:${pool}`);
      return;
    }
    const button = form.querySelector('button');
    if (button.getAttribute('aria-disabled') === 'true') return;
    // The icon turns while the providers are asked again; the line beside it says so, then gives the new time.
    const stamp = document.querySelector('.stamp');
    const before = stamp ? stamp.textContent : '';
    button.setAttribute('aria-disabled', 'true'); form.setAttribute('aria-busy', 'true'); form.classList.add('busy');
    if (stamp) stamp.textContent = 'Reading the limits again…';
    try {
      const data = await post(form.action, body);
      update(data, key => saver.pending(key));
      compare?.();
      const failed = Object.entries(data.refresh || {})
        .filter(([, value]) => value !== 'refreshed' && value !== 'kept newer stored snapshot')
        .map(([pool]) => document.getElementById(`pool-${pool}`)?.dataset.searchLabel || pool);
      say(!failed.length ? 'Limits read again.' :
        `Could not read ${failed.length === 1 ? 'one plan' : failed.length + ' plans'} (${failed.join(', ')}); their last reading stays.`);
    } catch (_) {
      if (stamp) stamp.textContent = before;
      say('Could not read the limits. The last reading stays. Try again.');
    } finally {
      button.removeAttribute('aria-disabled'); form.removeAttribute('aria-busy'); form.classList.remove('busy');
    }
  });

  // ---- share cards: copy as text, save as an image, print ----
  for (const card of document.querySelectorAll('.share-card')) {
    const say = (text) => { const out = card.querySelector('.share-status'); if (out) out.textContent = text; };
    card.querySelector('[data-share-copy]')?.addEventListener('click', async () => {
      const text = card.querySelector('.share-text')?.value || '';
      say((await Crossfeed.copyText(text, window.navigator, document)) ? 'Copied.' : 'Could not copy. Use Print or Save image.');
    });
    card.querySelector('[data-share-image]')?.addEventListener('click', () => {
      try {
        // A card sent to someone else is always paper and ink, whatever the viewer's theme.
        const canvas = Crossfeed.drawCard(document, JSON.parse(card.dataset.lines), {paper: '#FAF9F4', ink: '#14130F', quiet: '#4D493F', rule: '#DDD8CC', strong: '#8C877C'});
        canvas.toBlob((blob) => {
          if (!blob) { say('Could not make the image.'); return; }
          const link = document.createElement('a');
          link.href = URL.createObjectURL(blob);
          link.download = `shared-subscriptions-${card.dataset.person}.png`;
          document.body.append(link); link.click(); link.remove();
          window.setTimeout(() => URL.revokeObjectURL(link.href), 4000);
          say('Image saved.');
        }, 'image/png');
      } catch (_) { say('Could not make the image.'); }
    });
  }
  document.querySelector('[data-print]')?.addEventListener('click', () => window.print());

  // ---- copy what agents read: the control at the block's top right, with a "Copied" state ----
  for (const button of document.querySelectorAll('[data-copy-block]')) {
    button.addEventListener('click', async () => {
      const block = button.closest('.connect-copy');
      const done = await Crossfeed.copyText(block.querySelector('pre').textContent, window.navigator, document);
      block.querySelector('.copy-status').textContent = done ? 'Copied.' : 'Could not copy. Select and copy the text.';
    });
  }
  const copyButton = document.querySelector('.copy');
  let copyTimer = 0;
  copyButton?.addEventListener('click', async () => {
    const text = document.querySelector('.agents pre')?.textContent || '';
    const done = await Crossfeed.copyText(text, window.navigator, document);
    const word = copyButton.querySelector('.cw');
    window.clearTimeout(copyTimer);
    copyButton.classList.toggle('done', done);
    if (word) word.textContent = done ? 'Copied' : 'Copy';
    copyButton.setAttribute('aria-label', done ? 'Copied what agents read' : 'Copy what agents read');
    say(done ? 'Copied what agents read.' : 'Could not copy. Select the text and copy it by hand.');
    copyTimer = window.setTimeout(() => {
      copyButton.classList.remove('done');
      if (word) word.textContent = 'Copy';
      copyButton.setAttribute('aria-label', 'Copy what agents read');
    }, 1800);
  });

  // ---- each slider is one radio group: Tab reaches it once, the arrow keys move and save ----
  for (const form of document.querySelectorAll('.lv')) {
    const stops = [...form.querySelectorAll('.stop')];
    for (const button of stops) button.tabIndex = button.classList.contains('on') ? 0 : -1;
    form.addEventListener('keydown', event => {
      const step = {ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1}[event.key];
      const edge = {Home: 0, End: stops.length - 1}[event.key];
      if (step === undefined && edge === undefined) return;
      event.preventDefault();
      const at = stops.findIndex(button => button.classList.contains('on'));
      const next = stops[edge !== undefined ? edge : Math.max(0, Math.min(stops.length - 1, at + step))];
      if (!next || next.classList.contains('on')) return;
      next.focus();
      form.requestSubmit(next);
    });
  }

  // The front page's name may grow only into the room the tabs and tools leave. The CSS does the sizing
  // arithmetic from two numbers measured here: the name's own width and the room beside it on desktop. offsetWidth
  // is the untransformed layout width, so the scale never feeds back into the measurement. Fonts that swap in
  // and a tab that gets longer are both remeasured, so the name moves rather than overlapping the tabs.
  const mast = document.querySelector('.mast');
  const brand = mast?.querySelector('.brand');
  const nav = mast?.querySelector('.nav');
  const tools = mast?.querySelector('.bar-tools');
  if (brand && nav && tools && typeof window.ResizeObserver === 'function') {
    const measureHeader = () => {
      const root = document.documentElement;
      if (!root.classList.contains('front')) return;
      root.style.setProperty('--hbw', `${brand.offsetWidth + 1}px`);
      if (window.innerWidth <= 1000) { root.style.removeProperty('--hroom'); return; }   // the tabs have their own row here
      const style = window.getComputedStyle(mast);
      const room = mast.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight)
        - nav.offsetWidth - tools.offsetWidth - parseFloat(window.getComputedStyle(tools).marginLeft)
        - 24; // the clear space between the name and the tabs
      root.style.setProperty('--hroom', `${room}px`);
    };
    const observer = new window.ResizeObserver(measureHeader);
    for (const element of [mast, brand, nav, tools]) observer.observe(element);
    window.addEventListener('resize', measureHeader);
    document.fonts?.addEventListener?.('loadingdone', measureHeader);
    document.fonts?.ready.then(measureHeader);
    measureHeader();
  }

  // ---- stay current: quota readings age, and another tab or an agent may change a setting ----
  async function refresh() {
    if (saver.busy() || document.hidden || !status) return;
    const revision = saver.revision;
    try {
      const response = await window.fetch('/snapshot', {headers: {Accept: 'application/json'}});
      if (response.ok) {
        const data = await response.json();
        if (!saver.busy() && revision === saver.revision) update(data);
      }
    } catch (_) { /* Stored readings remain visible with their age. */ }
  }
  if (status) { window.setTimeout(refresh, 1000); window.setInterval(refresh, 30000); }
  return {update, showModels, showLevel, saver, openSearch, closeSearch};
}

if (typeof document !== 'undefined' && document.documentElement && typeof window !== 'undefined') boot(document, window);
if (typeof module === 'object' && module.exports) module.exports = {Crossfeed, boot};
