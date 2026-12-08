(() => {
  const id = document.querySelector('meta[name="session-id"]').content;
  const statusUrl = `/sessions/${id}/status`, voteUrl = `/sessions/${id}/vote`;
  const card = document.querySelector('#restaurant-card'), outcome = document.querySelector('#outcome');
  const voteButtons = [...document.querySelectorAll('.vote-button')];
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  let state, busy = false, activePlace = null;

  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  // Google Maps link that drops a pin at the restaurant's exact coordinates.
  function mapsUrl(place) {
    const lat = Number(place?.lat), lon = Number(place?.lon);
    if (!Number.isFinite(lat) || !Number.isFinite(lon)) return '';
    return `https://www.google.com/maps/search/?api=1&query=${lat.toFixed(6)}%2C${lon.toFixed(6)}`;
  }

  function render(data) {
    state = data;
    const session = data.session;
    document.querySelector('.round-badge').innerHTML = `ROUND <b>${session.round_no}</b>`;
    document.querySelector('.swipe-header .eyebrow').innerHTML = `<span class="live-dot"></span> ${session.state === 'runoff' ? 'QUICK RUNOFF' : 'GROUP SWIPE SESSION'}`;
    const f = data.filters || {};
    const selected = [...(f.cuisines || []).map((x) => x.replaceAll('_', ' ')), ...(f.open_now ? ['open now'] : []), ...(f.vegetarian ? ['vegetarian'] : []), ...(f.halal ? ['halal'] : [])];
    document.querySelector('.filter-summary').innerHTML = `<b>Search settings</b><small>${session.radius_m} m radius</small>${selected.map((x) => `<small>${esc(x)}</small>`).join('')}<small>Everyone swipes at their own pace. The deck updates live.</small>`;

    if (session.state === 'matched') { activePlace = null; if (!outcome.classList.contains('match-outcome')) showMatch(data); return; }
    if (session.state === 'no_match') { activePlace = null; showNoMatch(); return; }

    outcome.classList.add('hidden'); card.classList.remove('hidden');
    const current = data.places.find((p) => !data.own_votes[String(p.id)]);
    const voted = Object.keys(data.own_votes).length, total = data.places.length;
    document.querySelector('#progress-label').textContent = `${Math.min(voted, total)} of ${total} cards`;
    document.querySelector('#progress-bar').style.width = `${total ? Math.min(100, (voted / total) * 100) : 0}%`;
    document.querySelectorAll('.member-row').forEach((row) => {
      const votes = data.places.map((p) => p.votes?.[row.dataset.member]).filter(Boolean);
      row.querySelector('.member-vote').textContent = votes.length ? `${votes.length} ✓` : '…';
    });

    if (!current) {
      activePlace = null;
      card.classList.add('hidden');
      document.querySelector('#empty-deck').classList.remove('hidden');
      document.querySelector('#empty-deck span').textContent = 'Your votes are in. Waiting for your crew…';
      return;
    }
    document.querySelector('#empty-deck').classList.add('hidden');
    card.classList.remove('hidden');
    const yes = Object.values(current.votes || {}).filter((v) => v === 'yes').length;
    document.querySelector('.vote-legend').innerHTML = `<span>♥ ${yes} yes so far</span><span>${data.members.length} people</span>`;
    const changed = activePlace?.id !== current.id;
    activePlace = current;
    if (!changed) return;  // same card: don't rewrite it under the user's finger

    const distance = current.distance_m < 1000 ? `${current.distance_m} m` : `${(current.distance_m / 1000).toFixed(1)} km`;
    card.querySelector('.restaurant-name').textContent = current.name;
    card.querySelector('.restaurant-cuisine').textContent = `${current.cuisine} · ${distance} away`;
    card.querySelector('.card-category').textContent = current.category;
    card.querySelector('.restaurant-meta').innerHTML = [current.address, current.opening_hours ? `Hours: ${current.opening_hours}` : 'Hours not listed']
      .filter(Boolean).map((x) => `<span>${esc(x)}</span>`).join('');
    const link = card.querySelector('.maps-link');
    link.href = mapsUrl(current);
    link.classList.toggle('hidden', !link.href);
    const rating = card.querySelector('.rating-pill');
    if (current.rating_count) {
      rating.textContent = `★ ${Number(current.group_rating).toFixed(1)} · ${current.rating_count} group rating${current.rating_count === 1 ? '' : 's'}`;
      rating.classList.remove('hidden');
    } else rating.classList.add('hidden');
  }

  async function refresh() {
    try {
      const r = await fetch(statusUrl, { cache: 'no-store' });
      if (r.ok) render(await r.json());
    } catch (_) { /* next poll retries */ }
  }

  // ── Swipe animation ──
  function flyOut(vote) {
    const dir = vote === 'yes' ? 1 : -1;
    if (reduceMotion) return { finished: Promise.resolve(), cancel() {} };
    return card.animate(
      [
        { transform: card.style.transform || 'none', opacity: 1 },
        { transform: `translateX(${dir * 130}%) rotate(${dir * 16}deg)`, opacity: 0 },
      ],
      { duration: 320, easing: 'cubic-bezier(.4, 0, .2, 1)', fill: 'forwards' },
    );
  }

  function settleIn(out) {
    out.cancel();
    card.style.transform = '';
    if (!reduceMotion && !card.classList.contains('hidden')) {
      card.animate(
        [{ transform: 'translateY(14px) scale(.96)', opacity: 0 }, { transform: 'none', opacity: 1 }],
        { duration: 240, easing: 'cubic-bezier(.2, 0, 0, 1)' },
      );
    }
  }

  function setHot(vote) {
    voteButtons.forEach((b) => b.classList.toggle('is-hot', b.dataset.vote === vote));
  }

  async function cast(vote) {
    if (busy || !activePlace) return;
    busy = true;
    setHot(null);
    voteButtons.forEach((b) => { b.disabled = true; });
    const out = flyOut(vote);
    try {
      const r = await fetch(voteUrl, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ place_id: activePlace.id, vote }) });
      const x = await r.json();
      if (!r.ok) throw Error(x.error);
      await out.finished;
      activePlace = null;  // force the next card to render
      await refresh();
    } catch (err) {
      alert(err.message || 'Vote could not be saved.');
    } finally {
      settleIn(out);
      busy = false;
      voteButtons.forEach((b) => { b.disabled = false; });
    }
  }

  voteButtons.forEach((b) => b.addEventListener('click', () => cast(b.dataset.vote)));

  // ── Drag to swipe ──
  const THRESHOLD = 75;
  let dragStart = null;
  const springBack = () => {
    card.style.transition = 'transform .25s cubic-bezier(.2, 0, 0, 1)';
    card.style.transform = '';
    setHot(null);
  };
  card.addEventListener('pointerdown', (e) => {
    if (busy || e.target.closest('a,button')) return;
    dragStart = { x: e.clientX, y: e.clientY };
    card.setPointerCapture(e.pointerId);
  });
  card.addEventListener('pointermove', (e) => {
    if (!dragStart) return;
    const dx = e.clientX - dragStart.x;
    card.style.transition = 'none';
    card.style.transform = `translateX(${dx}px) rotate(${dx / 18}deg)`;
    setHot(Math.abs(dx) > THRESHOLD ? (dx > 0 ? 'yes' : 'no') : null);
  });
  card.addEventListener('pointercancel', () => { dragStart = null; springBack(); });
  card.addEventListener('pointerup', (e) => {
    if (!dragStart) return;
    const dx = e.clientX - dragStart.x, dy = e.clientY - dragStart.y;
    dragStart = null;
    if (Math.abs(dx) > THRESHOLD && Math.abs(dx) > Math.abs(dy) * 1.2) {
      card.style.transition = 'none';  // fly out from where the finger let go
      cast(dx > 0 ? 'yes' : 'no');
    } else springBack();
  });
  document.addEventListener('keydown', (e) => {
    if (e.target.closest('input,textarea,select,button,a')) return;
    if (e.key === 'ArrowRight') cast('yes');
    if (e.key === 'ArrowLeft') cast('no');
  });

  // ── Outcomes ──
  function showMatch(data) {
    card.classList.add('hidden');
    document.querySelector('#empty-deck').classList.add('hidden');
    const place = data.places.find((p) => p.id === data.session.match_place_id) || data.places[0];
    const url = mapsUrl(place);
    outcome.className = 'outcome match-outcome';
    outcome.innerHTML = `<span class="outcome-icon">✓</span><span class="eyebrow">UNANIMOUS. IT'S A MATCH.</span><h2>${esc(place?.name || 'Dinner is decided')}</h2><p>Your whole crew said yes. See you there?</p>${place ? `<div class="match-actions">${url ? `<a class="button" target="_blank" rel="noopener" href="${esc(url)}">Open in Google Maps ↗</a>` : ''}<button class="button button-outline" id="rate-toggle">Rate after your visit</button></div><form class="rating-form hidden" id="rating-form"><label>How was it? <select name="rating"><option value="5">★★★★★ Loved it</option><option value="4">★★★★ Great</option><option value="3">★★★ Good</option><option value="2">★★ So-so</option><option value="1">★ Not for us</option></select></label><textarea name="note" maxlength="500" placeholder="A note for next time (optional)"></textarea><button class="button">Save group rating</button><span class="rating-saved"></span></form>` : ''}`;
    document.querySelector('#rate-toggle')?.addEventListener('click', () => document.querySelector('#rating-form').classList.toggle('hidden'));
    document.querySelector('#rating-form')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const f = e.currentTarget;
      const r = await fetch(`/groups/${data.session.group_id}/places/${place.id}/rating`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(Object.fromEntries(new FormData(f))) });
      if (r.ok) f.querySelector('.rating-saved').textContent = 'Saved for your group!';
    });
  }

  function showNoMatch() {
    card.classList.add('hidden');
    document.querySelector('#empty-deck').classList.add('hidden');
    outcome.className = 'outcome';
    outcome.innerHTML = `<span class="outcome-icon">↻</span><span class="eyebrow">THE GROUP HAS SPOKEN</span><h2>No unanimous pick this time.</h2><p>Try another area or loosen a filter to get a fresh deck.</p><a class="button" href="/groups/${state.session.group_id}">Back to your group</a>`;
  }

  refresh();
  // Skip polls mid-swipe so the card isn't swapped while it's flying out.
  setInterval(() => { if (!busy) refresh(); }, 2500);
})();
