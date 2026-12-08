(() => {
  const MIN_PLACES = 5;
  const form = document.querySelector('#search-form');
  const $ = (sel) => document.querySelector(sel);
  const lat = $('#lat'), lon = $('#lon'), label = $('#location-label');
  const radiusInput = $('#radius'), radiusValue = $('#radius-value');
  const button = $('#search-button'), error = $('#search-error');
  const status = $('#deck-status'), statusCount = $('#deck-count'), statusMsg = $('#deck-message');
  const chips = [...form.querySelectorAll('[name=cuisines]')];
  const toggles = ['open_now', 'vegetarian', 'halal'].map((k) => form.querySelector(`[name=${k}]`));

  // ── Map, pin and radius circle ──
  const map = L.map('map', { scrollWheelZoom: false }).setView([33.8938, 35.5018], 12);
  L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 19, attribution: '© OpenStreetMap contributors' }).addTo(map);
  const circle = L.circle([33.8938, 35.5018], {
    radius: Number(radiusInput.value), color: '#0f766e', weight: 2.5, fillColor: '#14b8a6', fillOpacity: 0.15, interactive: false,
  }).addTo(map);
  let pin;

  const formatKm = (m) => (m < 1000 ? `${m} m` : `${(m / 1000).toFixed(m % 1000 ? (m % 500 ? 2 : 1) : 0)} km`);
  const fitCircle = () => map.fitBounds(circle.getBounds(), { padding: [24, 24], animate: false });

  function setPin(point, { fit = false } = {}) {
    lat.value = point.lat.toFixed(6); lon.value = point.lng.toFixed(6);
    if (pin) pin.setLatLng(point);
    else pin = L.marker(point, { draggable: true }).addTo(map)
      .on('drag', (e) => circle.setLatLng(e.target.getLatLng()))
      .on('dragend', (e) => setPin(e.target.getLatLng()));
    circle.setLatLng(point);
    label.textContent = `${lat.value}, ${lon.value}`;
    if (fit) fitCircle();
    schedulePreview();
  }

  function setRadius() {
    const meters = Number(radiusInput.value);
    circle.setRadius(meters);   // Leaflet circles are drawn in real meters
    radiusValue.textContent = formatKm(meters);
    radiusInput.style.setProperty('--fill', `${((meters - radiusInput.min) / (radiusInput.max - radiusInput.min)) * 100}%`);
  }

  map.on('click', (e) => setPin(e.latlng));
  radiusInput.addEventListener('input', () => { setRadius(); fitCircle(); schedulePreview(); });

  $('#locate').addEventListener('click', () => {
    if (!navigator.geolocation) { label.textContent = 'Location is unavailable; click the map instead.'; return; }
    label.textContent = 'Finding your location…';
    navigator.geolocation.getCurrentPosition(
      (pos) => setPin(L.latLng(pos.coords.latitude, pos.coords.longitude), { fit: true }),
      () => { label.textContent = 'Could not access location; click the map instead.'; },
      { timeout: 8000 },
    );
  });

  // ── Live restaurant counts ──
  const cache = new Map();
  let preview = null, timer = null, controller = null, seq = 0;

  function localTime() {
    const now = new Date();
    return { local_weekday: (now.getDay() + 6) % 7, local_minute: now.getHours() * 60 + now.getMinutes() };
  }

  function schedulePreview() {
    clearTimeout(timer);
    setStatus('loading', '…', 'Counting restaurants in range…');
    chips.forEach((c) => { c.closest('.check-chip').querySelector('.chip-count').textContent = '…'; });
    timer = setTimeout(loadPreview, 450);
  }

  async function loadPreview() {
    if (!lat.value) return;
    const body = { lat: lat.value, lon: lon.value, radius_m: radiusInput.value, ...localTime() };
    toggles.forEach((t) => { body[t.name] = t.checked; });
    const key = JSON.stringify([body.lat, body.lon, body.radius_m, body.open_now, body.vegetarian, body.halal]);
    const mine = ++seq;
    if (cache.has(key)) { preview = cache.get(key); renderCounts(); return; }
    controller?.abort(); controller = new AbortController();
    try {
      const r = await fetch(form.dataset.previewUrl, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), signal: controller.signal,
      });
      const data = await r.json();
      if (!r.ok) throw Error(data.error || 'Could not count restaurants.');
      cache.set(key, data);
      if (mine === seq) { preview = data; renderCounts(); }
    } catch (err) {
      if (err.name === 'AbortError' || mine !== seq) return;
      preview = null;
      chips.forEach((c) => { c.disabled = false; c.closest('.check-chip').classList.remove('is-empty'); c.closest('.check-chip').querySelector('.chip-count').textContent = ''; });
      setStatus('unknown', '?', `${err.message} You can still try to start the session.`);
      button.disabled = false;
    }
  }

  function renderCounts() {
    const dropped = [];
    if (!preview.cuisine_data) {
      // The data source returned no cuisine tags, so per-cuisine counts are unknown, not zero.
      chips.forEach((c) => {
        const chip = c.closest('.check-chip');
        chip.querySelector('.chip-count').textContent = '?';
        chip.classList.remove('is-empty'); chip.title = 'No cuisine data for this area'; c.disabled = false;
      });
      updateDeck();
      return;
    }
    chips.forEach((c) => {
      const n = preview.counts[c.value] ?? 0;
      const chip = c.closest('.check-chip');
      chip.querySelector('.chip-count').textContent = n;
      const tooFew = n < MIN_PLACES;
      chip.classList.toggle('is-empty', tooFew);
      chip.title = tooFew ? `Only ${n} nearby, need at least ${MIN_PLACES}` : `${n} nearby`;
      if (tooFew && c.checked) { c.checked = false; dropped.push(chip.textContent.replace(/\d+|…/g, '').trim()); }
      c.disabled = tooFew;
    });
    updateDeck(dropped);
  }

  function updateDeck(dropped = []) {
    if (!preview) return;
    const selected = chips.filter((c) => c.checked).map((c) => c.value);
    if (selected.length && !preview.cuisine_data) {
      setStatus('unknown', '?', 'No cuisine data for this area, so we can’t count matches. Clear the cuisines to see the full count, or try starting anyway.');
      button.disabled = false;
      return;
    }
    const n = selected.length
      ? preview.place_cuisines.filter((keys) => keys.some((k) => selected.includes(k))).length
      : preview.total;
    const note = dropped.length ? ` Removed ${dropped.join(', ')} (too few in range).` : '';
    if (n >= MIN_PLACES) {
      const deckCount = Math.min(n, preview.maximum);
      const capped = n > preview.maximum || (preview.capped && !selected.length);
      const backup = preview.source === 'photon' ? ' (Backup data source: cuisine and diet info unavailable right now.)' : '';
      setStatus('ok', capped ? `${deckCount} max` : deckCount, `${deckCount} restaurants${capped ? ` (maximum ${preview.maximum})` : ''} will be in your deck.${note}${backup}`);
      button.disabled = false;
    } else {
      const fix = selected.length ? 'Pick more cuisines, widen the radius, or turn off a filter.' : 'Widen the radius, move the pin, or turn off a filter.';
      setStatus('low', n, `Not enough to play: you need at least ${MIN_PLACES}. ${fix}${note}`);
      button.disabled = true;
    }
  }

  function setStatus(kind, count, message) {
    status.dataset.state = kind;
    statusCount.textContent = count;
    statusMsg.textContent = message;
    if (kind === 'loading') button.disabled = true;
  }

  chips.forEach((c) => c.addEventListener('change', () => updateDeck()));
  toggles.forEach((t) => t.addEventListener('change', schedulePreview));

  // ── Start the session ──
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    if (button.disabled) return;
    button.disabled = true; button.innerHTML = 'Building your deck…'; error.textContent = '';
    const body = { ...Object.fromEntries(new FormData(form)), ...localTime() };
    body.cuisines = chips.filter((x) => x.checked).map((x) => x.value);
    toggles.forEach((t) => { body[t.name] = t.checked; });
    try {
      const response = await fetch(form.action, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
      const result = await response.json();
      if (!response.ok) throw Error(result.error || 'Could not search.');
      location.href = result.redirect;
    } catch (err) {
      error.textContent = err.message;
      button.disabled = false; button.innerHTML = 'Find the deck <span>↗</span>';
    }
  });

  setRadius();
  setPin(L.latLng(33.8938, 35.5018), { fit: true });
})();
