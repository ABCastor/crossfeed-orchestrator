/* Device-local presentation only. Move the original controls, never clone a form or its state. */
(() => {
  'use strict';
  const main = document.querySelector('main');
  const $ = sel => main.querySelector(sel);
  const all = sel => [...main.querySelectorAll(sel)];
  const el = (tag, cls, text) => Object.assign(document.createElement(tag), {className: cls, textContent: text || ''});
  const btn = (label, cls, text) => {
    const b = el('button', cls, text); b.type = 'button'; b.setAttribute('aria-label', label); b.title = label; return b;
  };
  const grid = el('div', 'tile-grid');
  const cards = new Map();
  const nameOf = node => (node.querySelector('h2,h3,label,summary,a')?.textContent || '').trim();
  const add = (node, id, name, category) => {
    if (!node) return;
    const tile = el('section', 'board-tile'); tile.dataset.tile = id;
    tile.setAttribute('aria-label', name);
    const bar = el('div', 'tile-bar');
    const focus = btn(`Expand ${name}`, 'tile-focus', 'Expand');
    bar.append(el('span', 'tile-label', category), focus);
    const controls = el('div', 'tile-edit');
    const grip = btn(`Drag ${name}`, 'tile-grip', '⋮⋮');
    const prev = btn(`Move ${name} earlier`, 'tile-step', '←');
    const next = btn(`Move ${name} later`, 'tile-step', '→');
    const toggle = btn(`Remove ${name}`, 'tile-toggle', 'Remove');
    controls.append(grip, el('strong', '', name), prev, next, toggle);
    tile.append(bar, controls, node); grid.append(tile);
    cards.set(id, {tile, name, focus, grip, prev, next, toggle});
  };
  let root = main, title;
  const toolbar = el('div', 'board-toolbar');
  if ($('.wb-wallet')) {
    title = 'Providers';
    const wallet = $('.wb-wallet');
    // A bare legacy URL still serves a no-script comparison. The board has a separate Benchmarks route.
    $('#compare')?.remove();
    const tickets = all('.wb-tickets > article');
    const other = [$('#archived'), $('#provider-setup-tools'), ...all('main > .connect')];
    main.prepend(toolbar, grid); grid.classList.add('wb-wallet');
    for (const n of tickets) add(n, n.id, nameOf(n), 'Subscription');
    for (const [i,n] of other.entries()) add(n, n?.id || 'assistant', ['Archived models','Provider setup and history','Use your AI assistant','About'][i], 'Workbench');
    toolbar.append(wallet.querySelector('.quota-reading'));
    const note = wallet.querySelector('.wb-footnote'); grid.after(note); wallet.remove();
  } else if (location.pathname === '/usage') {
    title = 'Usage'; root = $('.us'); root.append(toolbar, grid);
    // A long route identity gets the whole first line on a phone; keep the real table headers.
    for (const table of all('.us-table')) {
      const labels = [...table.querySelectorAll('thead th')].map(th => th.textContent);
      for (const cell of table.querySelectorAll('td')) cell.dataset.column = labels[cell.cellIndex] || '';
    }
    for (const n of all('.us > section')) add(n, nameOf(n), nameOf(n), 'Usage');
  } else if (location.pathname === '/settings') {
    title = 'Settings'; root = $('.settings'); root.before(toolbar); root.append(grid);
    for (const n of all('.settings > .setting-row')) {
      const pool = n.querySelector('[name="pool"]')?.value;
      const name = nameOf(n) + (pool ? ` · ${pool}` : '');
      add(n, n.id || name, name, 'Preference');
    }
  } else if ($('.bench-page')) {
    title = 'Benchmarks'; root = $('.bench-page'); const ledger = $('.jobs-ledger');
    const models = $('.model-list'); const pending = $('.unmeasured-box');
    ledger.previousElementSibling.before(toolbar, grid);
    for (const [n, id] of [[ledger,'jobs'], [models,'models']]) {
      const heading = n.previousElementSibling, group = el('div','');
      group.append(heading, n); add(group, id, heading.textContent, 'Evidence');
    }
    const groups = el('div','evidence-groups');
    groups.append(pending, ...all('.model-group'));
    add(groups, 'pending', 'Model index', 'Evidence');
  } else return;
  document.documentElement.classList.add('tile-page');
  const heading = el('div', 'board-heading');
  if (title === 'Providers') heading.append(el('h1','','Provider board'));
  const edit = btn('Arrange tiles', 'board-arrange', 'Arrange tiles');
  toolbar.prepend(heading); toolbar.append(edit);
  const hint = el('p','tile-hint','Drag the grip or use the arrows. Add or remove tiles on this device only.');
  toolbar.after(hint); hint.hidden = true;
  const key = 'crossfeed.tiles.v1:' + (title === 'Benchmarks' ? '/benchmarks' : location.pathname);
  const defaults = [...cards.keys()]; let order = defaults.slice(), hidden = new Set(), focused = null, editing = false;
  try {
    const saved = JSON.parse(localStorage.getItem(key));
    if (Array.isArray(saved?.order)) {
      // The first visit after the graphs split keeps the saved relative order of all other tiles.
      const newGraphs = title === 'Usage' ? defaults.filter(id => ['Allowance history','Cost per day'].includes(id) && !saved.order.includes(id)) : [];
      order = [...new Set([...newGraphs, ...saved.order.filter(id => cards.has(id)), ...defaults])];
    }
    if (Array.isArray(saved?.hidden)) hidden = new Set(saved.hidden.filter(id => cards.has(id)));
  } catch (_) { /* Browser storage is optional. */ }
  function save() { try { localStorage.setItem(key, JSON.stringify({order, hidden:[...hidden]})); } catch (_) {} }
  function render() {
    grid.classList.toggle('editing', editing); grid.classList.toggle('focused', !!focused);
    hint.hidden = !editing; edit.textContent = editing ? 'Done arranging' : 'Arrange tiles';
    edit.setAttribute('aria-label', edit.textContent); edit.setAttribute('aria-pressed', String(editing));
    for (const [i,id] of order.entries()) {
      const {tile,name,focus,prev,next,toggle} = cards.get(id);
      if (grid.children[i] !== tile) grid.insertBefore(tile, grid.children[i] || null);
      tile.hidden = !editing && (hidden.has(id) || (!!focused && focused !== id));
      tile.classList.toggle('removed', hidden.has(id));
      tile.classList.toggle('expanded', focused === id);
      focus.setAttribute('aria-expanded', String(focused === id));
      focus.textContent = focused === id ? 'Back to board' : 'Expand';
      focus.setAttribute('aria-label', focused === id ? 'Back to board' : `Expand ${name}`); focus.title = focus.getAttribute('aria-label');
      toggle.textContent = hidden.has(id) ? 'Add' : 'Remove'; toggle.setAttribute('aria-label', `${toggle.textContent} ${name}`);
      prev.disabled = i === 0; next.disabled = i === order.length - 1;
    }
    empty.hidden = editing || hidden.size < cards.size;
  }
  const empty = el('p','tile-empty','No tiles on this board. Choose Arrange tiles to add one.'); grid.after(empty);
  edit.onclick = () => { focused = null; editing = !editing; render(); };
  function move(id, index) { order.splice(order.indexOf(id),1); order.splice(index,0,id); render(); save(); }
  for (const [id,c] of cards) {
    c.focus.onclick = () => { focused = focused === id ? null : id; render(); c.tile.scrollIntoView({block:'start'}); c.focus.focus({preventScroll:true}); };
    c.toggle.onclick = () => { if (!hidden.delete(id)) hidden.add(id); render(); save(); };
    for (const [b,d] of [[c.prev,-1],[c.next,1]]) b.onclick = () => { move(id, order.indexOf(id)+d); (b.disabled ? c.grip : b).focus(); };
    // In arrange mode cards are compact slots of equal height. D2 resolves the nearest legal slot.
    c.grip.onpointerdown = e => {
      if (!editing || !e.isPrimary || e.button !== 0) return;
      e.preventDefault(); const pid = e.pointerId, point = ev => ({x:ev.pageX,y:ev.pageY});
      const slots = order.map(k => { const r = cards.get(k).tile.getBoundingClientRect(); return {x:r.x+scrollX,y:r.y+scrollY}; });
      let marked;
      const drag = D2.begin({from:order.indexOf(id),view:i=>({card:slots[i]}),spec:D2.closest(order.map((_,i)=>i)),id:'card',axis:'xy',anchor:n=>n,p0:point(e),paint:(_,i)=>{
        marked?.classList.remove('landing'); marked = cards.get(order[i]).tile; marked.classList.add('landing');
      }});
      c.grip.setPointerCapture(pid); c.tile.classList.add('lifted');
      c.grip.onpointermove = ev => { if (ev.pointerId === pid) { if(ev.clientY > innerHeight-48) scrollBy(0,20); else if(ev.clientY < 48) scrollBy(0,-20); drag.move(point(ev)); } };
      const finish = ev => {
        if(ev.pointerId !== pid) return;
        c.grip.onpointermove = c.grip.onpointerup = c.grip.onlostpointercapture = null;
        c.tile.classList.remove('lifted'); marked?.classList.remove('landing');
        if(ev.type === 'pointerup') { drag.move(point(ev)); marked?.classList.remove('landing'); move(id,drag.end()); }
      };
      c.grip.onpointerup = c.grip.onlostpointercapture = finish;
    };
  }
  function reveal(target) {
    const id = target?.closest('[data-tile]')?.dataset.tile;
    if (!id) return;
    if (hidden.delete(id)) save(); focused = null; editing = false; render();
  }
  function anchor() {
    let target; try { target = document.getElementById(decodeURIComponent(location.hash.slice(1))); } catch (_) { return; }
    if (!target) return; reveal(target);
    for (let p = target; p; p = p.parentElement) if (p.matches('details')) p.open = true;
    if (target.closest('.board-tile') && !target.getClientRects().length) {
      focused = target.closest('.board-tile').dataset.tile; render();
    }
    target.scrollIntoView({block:'start'});
  }
  grid.addEventListener('crossfeed:reveal',e=>reveal(e.target));
  window.addEventListener('hashchange',anchor);
  window.addEventListener('keydown',e=>{ if(e.key==='Escape' && focused) cards.get(focused).focus.click(); });
  // Let the next tile start below the shorter neighbour instead of paying for a whole empty row.
  // Grid owns reading order; observers remeasure when a disclosure, font or viewport changes.
  if (title !== 'Benchmarks' && 'ResizeObserver' in window) {
    grid.classList.add('pack');
    const observer = new ResizeObserver(entries => {
      for (const {target} of entries) target.style.setProperty('--rows', Math.ceil((target.offsetHeight + 8) / 4));
    });
    for (const {tile} of cards.values()) observer.observe(tile);
  }
  render(); anchor();
  if (title === 'Benchmarks' && location.hash.startsWith('#model-')) {
    const initialHash = location.hash;
    document.fonts.ready.then(() => { if (location.hash === initialHash) anchor(); });
  }
})();
