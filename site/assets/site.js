/* Local data only. No analytics, external basemap, API keys or UI dependencies. */
'use strict';
const page = location.pathname.split('/').pop() || 'index.html';
document.querySelectorAll('#site-nav a').forEach(link => {
  if (link.getAttribute('href') === page) link.setAttribute('aria-current', 'page');
});
const toggle = document.querySelector('.menu-toggle');
const nav = document.querySelector('#site-nav');
function closeMenu() {
  nav.classList.remove('is-open');
  toggle.setAttribute('aria-expanded', 'false');
  toggle.querySelector('span').textContent = '＋';
}
toggle.addEventListener('click', () => {
  const expanded = toggle.getAttribute('aria-expanded') !== 'true';
  toggle.setAttribute('aria-expanded', String(expanded));
  nav.classList.toggle('is-open', expanded);
  toggle.querySelector('span').textContent = expanded ? '−' : '＋';
});
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && toggle.getAttribute('aria-expanded') === 'true') {
    closeMenu(); toggle.focus();
  }
});
nav.addEventListener('click', event => { if (event.target.closest('a')) closeMenu(); });

const number = value => Number(value).toLocaleString('en-US');
function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}
async function jsonAsset(name) {
  const response = await fetch(`assets/${name}.json`);
  if (!response.ok) throw new Error('Could not load published data');
  return response.json();
}
async function initHotspots() {
  const rows = await jsonAsset('hotspots');
  const list = document.querySelector('#hotspot-list');
  const detail = document.querySelector('#hotspot-detail');
  const count = document.querySelector('#hotspot-count');
  const search = document.querySelector('#hotspot-search');
  const filter = document.querySelector('#stability-filter');
  const more = document.querySelector('#load-more');
  let selected = new URLSearchParams(location.search).get('hotspot') || rows[0]?.hotspot_id;
  let limit = 15;
  let matches = rows;
  let svg;
  let zoom = 1;
  let center = [400,400];
  function updateView() {
    if (!svg) return;
    const side = 800 / zoom;
    const cx = Math.max(side/2, Math.min(800-side/2, center[0]));
    const cy = Math.max(side/2, Math.min(800-side/2, center[1]));
    svg.setAttribute('viewBox', `${cx-side/2} ${cy-side/2} ${side} ${side}`);
    document.querySelector('#zoom-in').disabled = zoom >= 4;
    document.querySelector('#zoom-out').disabled = zoom <= 1;
  }
  function updateMap() {
    if (!svg) return;
    const visible = new Set(matches.map(row => row.hotspot_id));
    svg.querySelectorAll('[data-hotspot]').forEach(point => {
      point.classList.toggle('is-selected',point.dataset.hotspot === selected);
      point.classList.toggle('is-filtered',!visible.has(point.dataset.hotspot));
      point.setAttribute('aria-label', `${point.querySelector('title').textContent}. Select hotspot`);
    });
  }
  function showDetail(row) {
    detail.replaceChildren();
    if (!row) { detail.hidden = true; return; }
    detail.hidden = false;
    selected = row.hotspot_id;
    center = [row.map_x,row.map_y];
    detail.append(el('span','detail-id',row.hotspot_id),el('h3','',row.name));
    if (row.parameter_sensitive) detail.append(el('span','tag warning','Parameter-sensitive'));
    else detail.append(el('span','tag','Minimum Jaccard ≥ 0.5'));
    if (row.diffuse_extent) detail.append(el('span','tag warning','Extent > 1 km'));
    const counts = el('div','detail-numbers');
    for (const [value,label] of [[row.crashes,'injury/fatal incidents'],[row.fit_locations,'distinct sites']]) {
      const item = el('div'); item.append(el('strong','',number(value)),el('span','',label)); counts.append(item);
    }
    detail.append(counts,el('p','detail-note',`Minimum parameter Jaccard: ${row.min_parameter_jaccard.toFixed(2)}. Counts refer to the whole cluster, not just its named intersection. Anchor names are descriptive; they do not define a risk boundary.`));
    updateMap(); updateView();
    list.querySelectorAll('button').forEach(button => button.setAttribute('aria-pressed',String(button.dataset.id === selected)));
  }
  function render() {
    const term = search.value.trim().toLowerCase();
    matches = rows.filter(row => (!term || `${row.hotspot_id} ${row.name}`.toLowerCase().includes(term)) &&
      (filter.value === 'all' || (filter.value === 'stable' ? !row.parameter_sensitive : row.parameter_sensitive)));
    count.textContent = `${number(matches.length)} of ${number(rows.length)} clusters · ordered by incident count`;
    list.replaceChildren();
    if (!matches.length) list.append(el('p','empty-message','No matching locations. Try another street or reset the filter.'));
    for (const row of matches.slice(0,limit)) {
      const button = el('button','hotspot-item'); button.type = 'button'; button.dataset.id = row.hotspot_id;
      const title = el('span'); title.append(el('small','',row.hotspot_id),document.createTextNode(row.name));
      button.append(title,el('span','list-count',number(row.crashes)));
      button.setAttribute('aria-label',`${row.hotspot_id}: ${row.name}, ${row.crashes} injury or fatal incidents`);
      button.setAttribute('aria-pressed',String(row.hotspot_id === selected));
      button.addEventListener('click',() => showDetail(row));
      list.append(button);
    }
    more.hidden = matches.length <= limit;
    showDetail(matches.find(row => row.hotspot_id === selected) || matches[0]);
    updateMap();
  }
  search.addEventListener('input',() => {limit=15;render();});
  filter.addEventListener('change',() => {limit=15;render();});
  more.addEventListener('click',() => {limit+=15;render();});
  render();
  // If the map request fails, the original static image and working list remain.
  try {
    const response = await fetch('assets/nyc-network.svg');
    if (!response.ok) throw new Error('Map unavailable');
    const doc = new DOMParser().parseFromString(await response.text(),'image/svg+xml');
    if (doc.querySelector('parsererror')) throw new Error('Invalid map');
    svg = document.importNode(doc.documentElement,true);
    svg.setAttribute('role', 'group');
    const map = document.querySelector('#hotspot-map'); map.replaceChildren(svg);
    svg.addEventListener('click',event => {
      const point = event.target.closest('[data-hotspot]'); if (!point) return;
      event.preventDefault(); const row = rows.find(item => item.hotspot_id === point.dataset.hotspot);
      showDetail(row);
    });
    document.querySelector('#zoom-in').addEventListener('click',() => {zoom=Math.min(4,zoom+1);updateView();});
    document.querySelector('#zoom-out').addEventListener('click',() => {zoom=Math.max(1,zoom-1);updateView();});
    document.querySelector('#zoom-reset').addEventListener('click',() => {zoom=1;center=[400,400];updateView();});
    updateMap(); updateView();
  } catch { document.querySelector('.map-controls').hidden = true; }
}
async function initCorridors() {
  const rows = await jsonAsset('corridors');
  const mode = document.querySelector('#corridor-mode');
  const chart = document.querySelector('#corridor-chart');
  function render() {
    const chosen = rows.filter(row => row.mode === mode.value && row.rate_available && row.corridor_named_records >= 100)
      .sort((a,b) => b.crashes_per_road_edge_km_year - a.crashes_per_road_edge_km_year).slice(0,8);
    chart.replaceChildren();
    if (!chosen.length) {chart.append(el('p','empty-message','No corridors meet this display filter.'));return;}
    const max = chosen[0].crashes_per_road_edge_km_year;
    for (const row of chosen) {
      const item = el('div','corridor-row');
      const name = el('div','corridor-name',row.la_corridor.toLowerCase());
      name.append(el('small','',`${number(row.crashes)} incidents · ${number(row.without_coords)} without usable coordinates`));
      const track = el('div','bar-track'); track.setAttribute('aria-hidden','true');
      const fill = el('div','bar-fill'); fill.style.width = `${100*row.crashes_per_road_edge_km_year/max}%`; track.append(fill);
      item.append(name,track,el('span','corridor-rate',row.crashes_per_road_edge_km_year.toFixed(2)));chart.append(item);
    }
  }
  mode.addEventListener('change',render);render();
}
if (document.querySelector('#hotspot-list')) initHotspots().catch(() => {
  document.querySelector('#hotspot-count').textContent = 'Data could not load. Reload the page or read the linked report below.';
  document.querySelector('.map-controls').hidden = true;
});
if (document.querySelector('#corridor-chart')) initCorridors().catch(() => {
  document.querySelector('#corridor-chart').textContent = 'Data could not load. Read the linked corridor report below.';
});

async function initCommutes() {
  const data = await jsonAsset('commutes');
  const choice = document.querySelector('#preset-choice');
  const modeButtons = [...document.querySelectorAll('[data-mode]')];
  const params = new URLSearchParams(location.search);
  let selected = data.presets.find(p => p.id === params.get('preset')) || data.presets[0];
  let routeIndex = Math.max(0, Math.min(selected.routes.length-1, Number.parseInt(params.get('route'),10) || 0));
  const labels = {walk:'Walking',bike:'Cycling',drive:'Driving'};
  const fmt = (value,digits=1) => value === null || value === undefined ? 'Unavailable' : Number(value).toLocaleString('en-US',{maximumFractionDigits:digits,minimumFractionDigits:digits});
  const put = (id,text) => {document.getElementById(id).textContent=text;};
  const reasons = {off_street:'No matching road record',no_usable_rate:'Corridor rate unavailable',port_authority:'Port Authority coverage unavailable',expressway_not_scored_for_mode:'Expressway outside this mode',independent_path:'Independent path outside coverage',unverified_path_type:'Unverified path or road type'};
  function fillChoices() {
    choice.replaceChildren();
    for (const p of data.presets.filter(p => p.mode === selected.mode)) {
      const option = el('option','',p.title); option.value=p.id; choice.append(option);
    }
    choice.value=selected.id;
    modeButtons.forEach(b => b.setAttribute('aria-pressed',String(b.dataset.mode === selected.mode)));
  }
  function render() {
    const r=selected.routes[routeIndex];
    const map=document.querySelector('#preset-map'); map.src=`${selected.map}#route-${routeIndex}`;
    map.alt=`${selected.title}, route ${routeIndex+1}: actual route with covered street, corridor estimate and uncovered sections`;
    put('preset-mode-label',`${labels[selected.mode]} / ${routeIndex===0 ? 'main route' : `alternative ${routeIndex}`}`);
    put('preset-title',selected.title); put('preset-description',selected.description);
    const endpoints=document.querySelector('#preset-endpoints'); endpoints.replaceChildren(document.createTextNode(`A: ${selected.origin.label}`),el('br'),document.createTextNode(`B: ${selected.destination.label}`));
    const alternatives=document.querySelector('#preset-alternatives'); alternatives.replaceChildren();
    selected.routes.forEach((_,i) => {
      const b=el('button','',i===0 ? 'Main route' : `Alternative ${i}`); b.type='button'; b.setAttribute('aria-pressed',String(i===routeIndex));
      b.addEventListener('click',() => {routeIndex=i;render();}); alternatives.append(b);
    });
    put('preset-crashes',fmt(r.crashes.total));
    put('preset-count-label',selected.mode==='drive' ? 'Recorded crashes + corridor estimates' : `${selected.mode==='walk'?'Pedestrian':'Cyclist / micromobility'} crashes + any corridor estimates`);
    put('preset-density',fmt(r.metrics.crashes_per_km)); put('preset-coverage',`${fmt(r.coverage.coverage_share*100,0)}%`);
    put('preset-percentile',r.percentile === null ? 'Unavailable' : fmt(r.percentile));
    put('preset-trip',`${fmt(r.distance_km,2)} km · ${fmt(r.duration_min,0)} min · ${fmt(r.coverage.covered_km,2)} km covered`);
    put('preset-comparison',r.percentile === null ? 'No valid reference comparison is available for this route. Unavailable is not a zero percentile.' : `${r.percentile_provisional ? 'Provisional percentile' : 'Percentile'} against ${r.percentile_reference_n} eligible ${r.percentile_bin} ${labels[selected.mode].toLowerCase()} routes. Higher means more recorded crashes per covered km, not higher personal risk.`);
    const warning=document.querySelector('#preset-warning'); warning.hidden=!r.low_data; warning.textContent=r.low_data_reasons.join(' ');
    const hours=document.querySelector('#preset-hours'); hours.replaceChildren();
    const max=Math.max(1,...r.hourly.counts);
    r.hourly.counts.forEach((n,h) => {const bar=el('span','hour-bar');bar.style.height=`${Math.max(1,100*n/max)}%`;bar.title=`${String(h).padStart(2,'0')}:00 — ${n} crashes`;hours.append(bar);});
    hours.setAttribute('aria-label',r.hourly.counts.map((n,h) => `${h}:00, ${n}`).join('; '));
    put('preset-hour-note',`${number(r.hourly.total)} timed surface-street records. Corridor estimates are not included. ${r.hourly.worst_hours.length ? 'Highest recorded hours: '+r.hourly.worst_hours.map(x=>`${String(x.hour).padStart(2,'0')}:00 (${x.count})`).join(', ')+'.' : 'Too few records for the highest-hour summary.'}`);
    const uncovered=document.querySelector('#preset-uncovered'); uncovered.replaceChildren();
    Object.entries(r.coverage.not_covered_km).filter(([,km]) => km>0).forEach(([reason,km]) => {const row=el('p','coverage-reason');row.append(el('span','',reasons[reason]||reason.replaceAll('_',' ')),el('strong','',`${fmt(km,3)} km`));uncovered.append(row);});
    if (!uncovered.children.length) uncovered.append(el('p','preset-caption','The published route has no uncovered length at the reported precision.'));
    put('preset-injury',`Primary-mode injury crashes / estimates: ${fmt(r.crashes.injury)}. Fatal crashes / estimates: ${fmt(r.crashes.fatal)}. Hotspot clusters nearby: ${r.hotspots.length}; their boundaries are approximate.`);
    const notes=document.querySelector('#preset-notes');notes.replaceChildren(...r.data_notes.map(n=>el('li','',n)));
    put('preset-geocode',selected.geocode_notes.length ? 'Endpoint notes: '+selected.geocode_notes.join(' ') : 'Endpoints use the fixed locations recorded with this preset.');
    document.querySelector('#preset-extra').hidden=false;
    put('preset-load-status',`Published ${data.generated_at.slice(0,10)} · ${data.reference_count} reference routes · ${labels[selected.mode]} · route ${routeIndex+1} of ${selected.routes.length}`);
    const url=new URL(location.href);url.searchParams.set('preset',selected.id);url.searchParams.set('route',String(routeIndex));history.replaceState(null,'',url);
  }
  modeButtons.forEach(b=>b.addEventListener('click',()=>{selected=data.presets.find(p=>p.mode===b.dataset.mode);routeIndex=0;fillChoices();render();}));
  choice.addEventListener('change',()=>{selected=data.presets.find(p=>p.id===choice.value);routeIndex=0;render();});
  fillChoices();render();
}
if (document.querySelector('#preset-explorer')) initCommutes().catch(() => {
  document.querySelector('#preset-load-status').textContent='Interactive data could not load. The first published result and all 12 main-route summaries below remain available.';
  document.querySelectorAll('#preset-explorer button,#preset-choice').forEach(control=>{control.disabled=true;});
});
