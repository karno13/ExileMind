const $ = id => document.getElementById(id)
const optSearch = $('opt-search')
const actions = ['run', 'stop', 'resume', 'report']
const number = n => n == null ? '—' : n.toLocaleString('pl-PL', { maximumFractionDigits: 2 })
const clock = n => [Math.floor(n / 3600), Math.floor(n / 60) % 60, Math.floor(n) % 60]
  .map(x => String(x).padStart(2, '0')).join(':')

let data = null
let pending = false
let activeTab = 'characters'

let kbStatus = null
let kbSearchTimer = null
let selectedEntityId = null
let lastKbSnapshotKey = null

function switchTab(tab) {
  window.scrollTo(0, 0)
  activeTab = tab
  for (const button of document.querySelectorAll('.tab'))
    button.setAttribute('aria-pressed', String(button.id === 'tab-' + tab))
  $('view-characters').hidden = tab !== 'characters'
  $('tab-characters').classList.toggle('active', tab === 'characters')
  if (tab === 'characters') characterAction('list')
  $('view-opt').hidden = tab !== 'opt'
  $('view-kb').hidden = tab !== 'kb'
  $('tab-opt').classList.toggle('active', tab === 'opt')
  $('tab-kb').classList.toggle('active', tab === 'kb')
  if (tab === 'kb') refreshKnowledge(true)
}

$('tab-opt').onclick = () => switchTab('opt')
$('tab-kb').onclick = () => switchTab('kb')

const char = key => $('char-' + key)
let currentCharacter, fileXML
$('tab-characters').onclick = () => switchTab('characters')

function setImport(open) {
  char('import').hidden = !open
  $('open-import').setAttribute('aria-expanded', String(open))
  $('open-import').textContent = open ? '× Zamknij import' : '＋ Importuj'
}
$('open-import').onclick = () => setImport(char('import').hidden)

function showPane(id) {
  for (const button of $('subnav').children) {
    const target = button.getAttribute('aria-controls')
    button.setAttribute('aria-pressed', String(target === id))
    $(target).hidden = target !== id
  }
}
for (const button of $('subnav').children)
  button.onclick = () => showPane(button.getAttribute('aria-controls'))

function element(tag, text, className) {
  const node = document.createElement(tag)
  node.textContent = text
  if (className) node.className = className
  return node
}

function characterDetails(title, value, parent = char('report')) {
  const block = document.createElement('details')
  const label = document.createElement('summary')
  label.textContent = title
  const body = document.createElement('pre')
  body.textContent = JSON.stringify(value, null, 2)
  block.append(label, body)
  parent.append(block)
  return block
}

function resistanceChart(metrics) {
  const chart = element('div', '', 'resists')
  for (const [key, name] of [['FireResist','Ogień'], ['ColdResist','Zimno'], ['LightningResist','Błyskawice'], ['ChaosResist','Chaos']]) {
    const value = metrics[key]?.value
    if (!Number.isFinite(value)) continue
    const row = element('div', '', key)
    const bar = document.createElement('progress')
    bar.max = 100
    bar.value = Math.max(0, Math.min(100, value))
    bar.setAttribute('aria-label', name)
    row.append(element('span', name), bar, element('b', number(value) + '%'))
    chart.append(row)
  }
  return chart
}

function showOptimization(rec, measurement, metrics) {
  const r = rec.rankings
  const root = char('report')
  const pct = n => n == null ? 'brak danych' : (n > 0 ? '+' : '') + number(n) + '%'
  if (r.measurement_id !== measurement.measurement_id) {
    root.append(element('p', 'Od tego porównania wykonano nowy pomiar. Uruchom optymalizację ponownie.'))
    return
  }
  const best = rec.recommendations[0]
  const lead = element('div', '', 'suggestion')
  root.append(lead)
  const copy = element('div', '')
  lead.append(copy)
  copy.append(element('small', 'Najlepsza zamiana  /  ' + r.skill + '  ·  v' + rec.version_num))
  if (best) {
    copy.append(element('h3', best.old + '  →  ' + best.candidate),
      element('p', 'Wynik powtórzony w PoB2. Sprawdź dostępność i warunki działania gema w grze.'))
    const change = element('div', '', 'change')
    change.append(element('b', pct(best.gain)), element('span', number(best.dps) + ' DPS'))
    lead.append(change)
  } else copy.append(element('p', !r.supports ? 'Brak aktywnych supportów do wymiany.' :
    !r.candidates.length ? 'Brak kandydatów. Sprawdź bazę wiedzy i grupę.' :
    r.tested ? 'Brak potwierdzonego wzrostu DPS.' : 'Nie udało się potwierdzić zamiany. Sprawdź szczegóły prób.'))
  if (r.gaps.length) {
    characterDetails('Wynik częściowy · PoB2 pomija efekty (' + r.gaps.length + '). Kolejność może się zmienić.', r.gaps, lead)
  }
  const grid = element('div', '', 'analysis')
  root.append(grid)
  const ranking = element('div', '', 'results')
  const side = element('div', '', 'results')
  grid.append(ranking, side)
  ranking.append(element('h3', 'Ranking zamian'), element('p',
    r.tested + ' pomiarów  ·  ' + r.rejected.length + ' odrzuconych  ·  ' + r.failed.length + ' grup z błędem'))
  side.append(element('h3', 'Diagnoza buildu'))
  side.append(resistanceChart(metrics))
  for (const item of r.diagnosis) side.append(element('p', item))
  if (r.tested) {
    const table = document.createElement('table')
    const head = table.createTHead().insertRow()
    for (const name of ['Zamiana', 'DPS', 'Δ DPS', 'Δ Mana/s', 'Δ EHP']) head.append(element('th', name))
    const body = table.createTBody()
    const filters = element('div', '', 'filters')
    const choices = [
      ['Wszystkie', () => true],
      ['Wzrost DPS', v => v.gain > 0],
      ['Bez wzrostu kosztu many', v => v.mana != null && v.mana <= 0]
    ]
    for (const [label, include] of choices) {
      const button = element('button', label)
      filters.append(button)
      button.onclick = () => {
        for (const b of filters.children) b.setAttribute('aria-pressed', String(b === button))
        body.replaceChildren()
        for (const v of r.ranking.filter(include)) {
          const tr = body.insertRow()
          for (const val of [v.old + ' → ' + v.candidate, number(v.dps), pct(v.gain), pct(v.mana), pct(v.ehp)])
            tr.insertCell().textContent = val
          if (v.gain) tr.cells[2].className = v.gain > 0 ? 'gain' : 'loss'
        }
        if (!body.rows.length) {
          const cell = body.insertRow().insertCell()
          cell.colSpan = 5
          cell.textContent = 'Brak zamian spełniających warunek.'
        }
      }
    }
    ranking.append(filters)
    filters.firstChild.click()
    const wrap = document.createElement('div')
    wrap.className = 'swap-results'
    wrap.append(table)
    ranking.append(wrap, element('p', 'Każda zamiana dotyczy oryginału. Nie sumuj zysków. Ranking pomija ceny.'))
  }
  characterDetails('Szczegóły prób i odrzucenia', r, ranking)
  side.append(element('h3', 'Rozwój · do 10 pkt'))
  const line = text => side.append(element('p', text))
  line('Sprzęt i drzewko to wskazówki bez pomiaru zmian w PoB2. Ścieżki są alternatywne.')
  if (!r.paths.length) line('Brak dopasowanych ścieżek w lokalnej bazie.')
  for (const p of r.paths.slice(0, 3)) {
    line(p.name + ' · ' + p.point_cost + ' pkt · ' + p.stats.join(' · '))
    line('Kolejne węzły · ' + p.path_node_ids.join(' → '))
  }
}

function showCharacter({rows, character: c, version, choice, resolved, measurement: m}) {
  if (!c || !currentCharacter) setImport(!c)
  currentCharacter = c
  char('list').hidden = !c
  $('open-import').hidden = !c
  char('title').textContent = c?.display_name || 'Moje postacie'
  char('summary').textContent = c ? [c.class_name, c.ascendancy_name, 'Poziom ' + (c.character_level ?? '—')].filter(Boolean).join('   /   ') : 'Biblioteka lokalna'
  char('skill').textContent = m ? m.intelligence.skills.main_skill.name + '   ·   Grupa ' + m.intelligence.selected_group + '   ·   v' + version :
    c ? 'Wybierz grupę i uruchom analizę PoB2' : 'Wczytaj build z Path of Building 2'
  showPane('char-report')
  const stats = char('stats')
  stats.replaceChildren()
  char('detail').hidden = !c
  char('report').replaceChildren()
  char('swap').hidden = true
  if (m) {
    const metrics = Object.assign({}, m.stats.offence, m.stats.defence, m.stats.resources)
    const overview = document.createElement('section')
    overview.className = 'kb-cards'
    for (const [key, title] of [['CombinedDPS', 'Combined DPS'], ['Life', 'Życie'], ['TotalEHP', 'Efektywne zdrowie']]) {
      const card = document.createElement('article')
      const label = document.createElement('small')
      const value = document.createElement('h2')
      label.textContent = title
      value.textContent = number(metrics[key]?.value)
      card.append($('emblems').content.getElementById('icon-' + key).cloneNode(true), label, value)
      overview.append(card)
    }
    char('report').append(overview)
    const supports = m.intelligence.skills.main_skill.active_supports
    char('slot').replaceChildren(...supports.map(s => new Option(s.name, s.gem_index)))
    char('hypotheses').replaceChildren(...(m.intelligence.knowledge?.support_hypotheses || []).map(s => new Option(s, s)))
    char('swap').hidden = !supports.length
    const rec = c.latest_recommendations
    if (rec?.rankings?.kind === 'automatic') showOptimization(rec, m, metrics)
    else if (rec) characterDetails('Ostatni wynik wymiany · Combined DPS', rec).open = true
    else char('report').append(element('p', 'Wybierz „Zoptymalizuj”, aby porównać zamiany supportów dla tej grupy.', 'results'))
  }
  char('add-version').hidden = !c
  char('version').disabled = !c
  if (!c) return
  char('list').replaceChildren(...rows.map(r => new Option(
    (r.is_active ? '★ ' : '') + r.display_name + (r.status === 'archived' ? ' (archiwum)' : ''), r.character_id)))
  char('list').value = c.character_id
  char('archive').textContent = c.status === 'archived' ? 'Przywróć' : 'Archiwizuj'
  for (const key of ['version', 'other']) {
    char(key).replaceChildren(...c.versions.map(v => {
      const label = 'v' + v.version_num + (key === 'other' ? ' · ' + v.created_utc : '')
      const option = new Option(label, v.version_num)
      option.title = v.created_utc
      return option
    }))
  }
  char('version').value = version
  char('other').value = c.versions.find(v => v.version_num !== version)?.version_num ?? version
  char('prefs').value = JSON.stringify(c.preferences, null, 2)
  char('group').replaceChildren(new Option(choice.is_ambiguous ? 'Wybierz główną grupę' : 'Automatycznie · #' + resolved, ''),
    ...choice.candidates.map(g => new Option('#' + g.group_index + ' ' + g.primary_gem + ' ' + g.label, g.group_index)))
  char('group').value = c.preferences.main_socket_group_override ?? m?.intelligence.selected_group ?? ''
  const detail = (title, value) => characterDetails(title, value, stats)
  detail('Historia wersji, eksperymenty i dane postaci', c)
  if (!m) return
  const heading = document.createElement('h3')
  heading.textContent = [m.intelligence.skills.main_skill.name, 'grupa ' + m.intelligence.selected_group,
    ...m.intelligence.archetypes.map(a => a.label), m.created_utc].join(' · ')
  stats.prepend(heading, resistanceChart({...m.stats.defence, ...m.stats.resources}))
  detail('Archetypy i dowody', m.intelligence.archetypes)
  detail('Analiza buildu i dopasowania bazy wiedzy', m.intelligence)
  detail('Zasoby, obrażenia i ochrona', m.stats.derived)
  detail('Pokrycie, ostrzeżenia i nieobsługiwane modyfikatory',
    [m.stats.coverage, m.stats.warnings, m.stats.unsupported_mods])
  for (const domain of ['offence', 'defence', 'resources', 'utility']) {
    const block = detail({offence:'Atak', defence:'Obrona', resources:'Zasoby', utility:'Użyteczność'}[domain], null)
    const grid = document.createElement('table')
    block.lastChild.replaceWith(grid)
    const header = grid.insertRow()
    for (const text of ['Metryka', 'Wartość', 'Jednostka', 'Źródło', 'Scenariusz']) header.insertCell().textContent = text
    for (const metric of Object.values(m.stats[domain])) {
      const row = grid.insertRow()
      for (const text of [metric.name, number(metric.value), metric.unit, metric.source, metric.scenario])
        row.insertCell().textContent = text
    }
  }
}

async function characterAction(action) {
  if (char('controls').disabled) return
  const id = char('list').value
  const version = Number(char('version').value) || null
  const payload = {action, id, version, other: Number(char('other').value),
    slot: Number(char('slot').value), candidate: char('candidate').value.trim(),
    group: Number(char('group').value) || null, archived: currentCharacter?.status !== 'archived'}
  char('status').textContent = ''
  try {
    if (action === 'delete' && !(payload.confirmed = confirm('Usunąć wszystkie wersje ' + currentCharacter.display_name + '?'))) return
    if (action === 'rename' && !(payload.name = prompt('Nowa nazwa', currentCharacter.display_name))) return
    if (action === 'preferences') payload.preferences = JSON.parse(char('prefs').value)
    if (action === 'import' || action === 'version') {
      payload.source = fileXML ?? char('source').value
      payload.name = char('name').value
    }
    char('controls').disabled = true
    char('status').textContent = action === 'optimize'
      ? 'PoB2 mierzy bazę i porównuje supporty na kopii postaci. Może to potrwać kilka minut…'
      : action === 'analyze' ? 'Trwa pomiar PoB2…' : 'Przetwarzanie…'
    const response = await fetch('/characters', {method:'POST', headers:{'X-Panel':'1','Content-Type':'application/json'},
      body:JSON.stringify(payload)})
    const result = await response.json()
    if (!response.ok) throw Error(result.message)
    if (action === 'export') {
      const link = document.createElement('a')
      link.href = URL.createObjectURL(new Blob([result.content], {type:'application/xml'}))
      link.download = id + '-v' + version + '.xml'
      link.click()
      setTimeout(() => URL.revokeObjectURL(link.href), 5000)
    } else if (action === 'compare') {
      const block = characterDetails('v' + version + ' → v' + payload.other, result)
      showPane('char-report')
      char('report').prepend(block)
      block.open = true
    } else {
      showCharacter(result)
      if (action === 'optimize') char('report').scrollIntoView({block: 'start'})
      if (payload.source) {
        setImport(false)
        fileXML = undefined
        char('file').value = char('source').value = char('name').value = ''
        updateProfileHint()
      }
    }
    char('status').textContent = ''
  } catch (e) {
    char('status').textContent = e.message
  } finally {
    char('controls').disabled = false
  }
}

async function readCharacter(file) {
  if (!file || char('controls').disabled) return
  char('controls').disabled = true
  fileXML = undefined
  char('source').value = ''
  updateProfileHint()
  try {
    if (file.size > 8388608) throw Error('Limit XML wynosi 8 MiB.')
    fileXML = new TextDecoder('utf-8', {fatal:true, ignoreBOM:true}).decode(await file.arrayBuffer())
    char('status').textContent = file.name + ' · wybierz import lub dodanie wersji'
  } catch (e) {
    char('status').textContent = e.message
  } finally {
    char('controls').disabled = false
  }
}
function updateProfileHint() {
  const url = char('source').value.trim()
  const hint = char('profile')
  hint.hidden = !url.startsWith('https://poe.ninja/poe2/profile/')
  const link = hint.querySelector('a')
  if (hint.hidden) link.removeAttribute('href')
  else link.href = url
}

char('source').oninput = () => {
  fileXML = undefined
  char('file').value = char('status').textContent = ''
  updateProfileHint()
}
char('file').onchange = e => readCharacter(e.target.files[0])
char('controls').ondragover = e => e.preventDefault()
char('controls').ondrop = e => { e.preventDefault(); readCharacter(e.dataTransfer.files[0]) }
char('list').onchange = () => { char('version').selectedIndex = -1; characterAction('list') }
char('version').onchange = () => characterAction('list')
for (const button of document.querySelectorAll('[data-char]')) button.onclick = () => characterAction(button.dataset.char)

function table() {
  const body = $('opt-tbody')
  body.replaceChildren()
  const base = data?.rows.find(r => r.is_baseline)?.combined_dps
  for (const r of data?.rows || []) {
    if (!r.is_baseline && !r.candidate_label.toLowerCase().includes(optSearch.value.toLowerCase())) continue
    const row = body.insertRow()
    row.insertCell().textContent = r.is_baseline ? 'Baza' : r.candidate_label
    row.insertCell().textContent = number(r.combined_dps)
    const delta = row.insertCell()
    const pct = base ? 100 * (r.combined_dps / base - 1) : null
    delta.textContent = pct == null ? 'unknown' : (pct > 0 ? '+' : '') + number(pct) + '%'
    delta.className = pct > 0 ? 'gain' : pct < 0 ? 'loss' : ''
    row.insertCell().textContent = number(r.mana_per_sec)
    row.insertCell().textContent = number(r.total_ehp)
  }
  $('empty').textContent = !body.rows.length ? 'Brak wyników.' :
    optSearch.value && !body.querySelector('tr:nth-child(2)') && base ? 'Brak pasujących wariantów.' :
      'Baza i maksymalnie 10 najlepszych wariantów według Combined DPS.'
}
optSearch.oninput = table

function render() {
  const { run: r, jobs: j, best_variant: b, busy, active_process, stop_requested } = data
  const states = { exhausted: 'Kolejka wyczerpana', completed: 'Zakończono', stopped: 'Wstrzymano', paused: 'Pauza', failed: 'Błąd', running: 'Przerwano' }
  $('state').classList.toggle('error', !busy && Boolean(data.exit_code || r?.status === 'failed'))
  $('state').textContent = busy ? (stop_requested ? 'Zatrzymywanie' : 'Obliczenia') :
    data.exit_code ? 'Błąd · sprawdź local/panel.log' : states[r?.status] || r?.status || 'Gotowy'
  $('version').textContent = 'PoB2  /  ' + (r?.pob_version ?? 'unknown')
  $('score').textContent = number(b?.combined_dps)
  $('winner').textContent = b?.candidate_label ?? 'Brak pomiaru'
  $('time').textContent = r ? clock(r.elapsed_seconds) + ' / ' + clock(r.budget_seconds) : '—'
  $('opt-progress').value = r?.budget_seconds ? r.elapsed_seconds / r.budget_seconds : 0
  $('saved').textContent = r ? 'Ostatni zapis · ' + new Date(r.updated_utc).toLocaleString('pl-PL') : ''
  $('jobs').textContent = j ? ['Gotowe ' + j.done, 'Oczekujące ' + j.queued, 'W toku ' + j.leased,
    'Nieprawidłowe ' + j.invalid, 'Nieobsługiwane ' + j.unsupported, 'Błędy ' + j.failed].join('   ·   ') : 'Brak zadań'
  $('session').textContent = r?.run_id ?? 'Wybierz czas i rozpocznij pierwszą sesję.'
  $('run').disabled = busy
  $('stop').disabled = !active_process || stop_requested
  $('resume').disabled = busy || !['stopped', 'paused', 'running', 'failed'].includes(r?.status)
  $('report').disabled = busy || !r
  table()
}

async function refresh(action) {
  if (pending) return
  if (action === 'run' && !$('resume').disabled && !confirm('Rozpocząć nową sesję zamiast wznowienia ostatniej?')) return
  pending = true
  if (action) actions.forEach(id => $(id).disabled = true)
  try {
    if (action) {
      const res = await fetch('/' + action, { method: 'POST', headers: { 'X-Panel': '1', 'X-Budget': $('budget').value } })
      $('message').textContent = (await res.json()).message || 'Odmowa dostępu'
    }
    const res = await fetch('/status')
    if (!res.ok) throw Error()
    data = await res.json()
    render()
  } catch {
    $('state').classList.add('error')
    $('state').textContent = 'Brak aktualnych danych'
    actions.forEach(id => $(id).disabled = true)
  } finally {
    pending = false
  }
}
actions.forEach(id => $(id).onclick = () => refresh(id))

// ---------------- Knowledge Base Tab ----------------

function populateCategoryFilter(categories) {
  const sel = $('kb-cat-filter')
  const prev = sel.value
  sel.replaceChildren()
  const allOpt = document.createElement('option')
  allOpt.value = ''
  allOpt.textContent = 'Wszystkie kategorie (' + (categories?.length || 0) + ')'
  sel.appendChild(allOpt)
  for (const c of categories || []) {
    const opt = document.createElement('option')
    opt.value = c.category
    opt.textContent = c.label_pl + ' (' + number(c.count) + ')'
    sel.appendChild(opt)
  }
  sel.value = prev
}

function renderKnowledgeStatus() {
  if (!kbStatus) return
  const tot = kbStatus.totals || {}
  const snap = kbStatus.latest_snapshot
  const v = snap || kbStatus.vendor_versions || {}

  $('kb-import').disabled = Boolean(kbStatus.kb_busy)
  const badge = $('kb-import-state')
  if (kbStatus.kb_busy) {
    badge.textContent = 'Import w toku (w tle)…'
    badge.className = 'badge busy'
  } else if (kbStatus.kb_exit_code && kbStatus.kb_exit_code !== 0) {
    badge.textContent = 'Błąd importu (kod ' + kbStatus.kb_exit_code + ')'
    badge.className = 'badge err'
  } else if (!kbStatus.db_exists) {
    badge.textContent = 'Brak bazy wiedzy'
    badge.className = 'badge'
  } else {
    badge.textContent = 'Zsynchronizowano (' + (snap?.status || 'ok') + ')'
    badge.className = 'badge ok'
  }

  const commitShort = (v.pob_commit || 'unknown').slice(0, 12)
  $('kb-version').textContent = 'PoB2 ' + (v.pob_version || 'unknown') + ' (' + commitShort + ')  •  ' + (v.game_version || 'unknown')
  const upd = snap?.finished_utc || snap?.started_utc
  $('kb-updated').textContent = upd ? 'Ostatni import · ' + new Date(upd).toLocaleString('pl-PL') : 'Jeszcze nie zaimportowano'

  $('kb-total-entities').textContent = number(tot.active_entities || 0)
  $('kb-cat-summary').textContent = 'Kategorie z danymi: ' + (tot.categories_populated || 0) + ' / ' + (tot.categories_defined || 0) +
    ' · FTS5: ' + (kbStatus.fts5_enabled ? 'AKTYWNE' : 'wyłączone')

  $('kb-total-relations').textContent = number(tot.total_relations || 0)
  $('kb-rel-summary').textContent = 'Bezpośrednie: ' + number(tot.direct_relations || 0) +
    ' · Wywnioskowane: ' + number(tot.inferred_relations || 0)

  const ratioPct = tot.active_entities ? (100 * (tot.complete_entities / tot.active_entities)) : 0
  $('kb-coverage-pct').textContent = tot.active_entities ? number(ratioPct) + '%' : '—'
  $('kb-source-meta').textContent = 'Pełna obsługa PoB2: ' + number(tot.complete_entities || 0) +
    ' · Częściowe/legacy: ' + number(tot.partial_or_legacy_entities || 0) +
    ' · Pliki źródeł: ' + number(kbStatus.sources_count || 0)

  const mb = (kbStatus.db_size_bytes || 0) / (1024 * 1024)
  $('kb-db-size').textContent = kbStatus.db_exists ? number(mb) + ' MB' : '0 MB'

  populateCategoryFilter(kbStatus.categories)

  const cbody = $('kb-cats-tbody')
  cbody.replaceChildren()
  for (const c of kbStatus.categories || []) {
    const tr = cbody.insertRow()
    tr.className = 'clickable'
    tr.onclick = () => {
      $('kb-cat-filter').value = c.category
      runKnowledgeSearch()
    }
    tr.insertCell().textContent = c.label_pl + ' (' + c.category + ')'
    tr.insertCell().textContent = number(c.count)
    tr.insertCell().textContent = number(c.complete_count)
    tr.insertCell().textContent = number(c.partial_count)
  }

  const diff = kbStatus.diff || {}
  const dc = diff.counts_by_change_type || { added: 0, modified: 0, removed: 0 }
  $('kb-snap-id').textContent = diff.snapshot_id || ''
  $('kb-diff-summary').textContent = diff.snapshot_id
    ? ('Zmiany w ostatniej migawce — dodane: ' + number(dc.added) + ' · zmienione: ' + number(dc.modified) + ' · usunięte: ' + number(dc.removed))
    : 'Brak zapisanych migawek zmian.'

  const hlist = $('kb-history-list')
  hlist.replaceChildren()
  for (const h of (diff.entries || []).slice(0, 15)) {
    const li = document.createElement('li')
    const tag = document.createElement('span')
    tag.className = 'origin-tag ' + (h.change_type === 'added' ? 'origin-direct' : 'origin-inferred')
    tag.textContent = h.change_type
    const btn = document.createElement('button')
    btn.type = 'button'
    btn.className = 'link-btn'
    btn.textContent = h.name + ' [' + h.category + ']'
    btn.onclick = () => loadKnowledgeEntity(h.entity_id)
    li.append(tag, btn)
    hlist.appendChild(li)
  }

  const errs = kbStatus.recent_errors || []
  if (!errs.length) {
    $('kb-errors').textContent = '0 błędów importu w ostatniej migawce.'
    $('kb-errors').className = 'muted'
  } else {
    $('kb-errors').textContent = errs.map(e => '[' + e.stage_name + '] ' + e.error_message).join(' | ')
    $('kb-errors').className = 'loss'
  }
  $('kb-disclaimer').textContent = kbStatus.coverage_disclaimer || ''
}

async function runKnowledgeSearch() {
  if (!kbStatus?.db_exists) {
    $('kb-results-tbody').replaceChildren()
    $('kb-search-meta').textContent = 'Zaimportuj bazę wiedzy, aby korzystać z wyszukiwarki FTS5.'
    return
  }
  const q = $('kb-search').value.trim()
  const cat = $('kb-cat-filter').value
  const params = new URLSearchParams({ q, category: cat, limit: '35' })
  const res = await fetch('/knowledge/search?' + params.toString())
  if (!res.ok) return
  const payload = await res.json()
  $('kb-search-meta').textContent = 'Wyniki: ' + payload.count + ' · silnik: ' + payload.engine + ' · czas: ' + number(payload.elapsed_ms) + ' ms'

  const tbody = $('kb-results-tbody')
  tbody.replaceChildren()
  for (const r of payload.results || []) {
    const tr = tbody.insertRow()
    tr.className = 'clickable' + (r.entity_id === selectedEntityId ? ' selected' : '')
    tr.onclick = () => loadKnowledgeEntity(r.entity_id)
    tr.insertCell().textContent = r.name
    tr.insertCell().textContent = r.category
    tr.insertCell().textContent = r.completeness_status
  }
  if (!selectedEntityId && payload.results?.length) {
    loadKnowledgeEntity(payload.results[0].entity_id)
  }
}

async function loadKnowledgeEntity(entityId) {
  selectedEntityId = entityId
  const res = await fetch('/knowledge/entity?id=' + encodeURIComponent(entityId))
  if (!res.ok) return
  const { entity, relations } = await res.json()

  $('kb-det-cat').textContent = (entity.category_label_pl || entity.category).toUpperCase() + '  •  ' + entity.completeness_status.toUpperCase()
  $('kb-det-title').textContent = entity.name
  $('kb-det-meta').textContent = 'ID: ' + entity.entity_id + ' · Źródło: ' + entity.source_id +
    ' · Wersja: v' + entity.version_num + ' · Hash: ' + entity.data_hash.slice(0, 14) + '…'
  $('kb-det-summary').textContent = entity.summary || ''

  const attrsBox = $('kb-det-attrs')
  attrsBox.replaceChildren()
  for (const a of entity.attributes || []) {
    const chip = document.createElement('span')
    chip.className = 'chip'
    const val = a.num_value != null ? number(a.num_value) : a.text_value
    chip.textContent = a.attr_key + ': ' + val + (a.unit ? ' ' + a.unit : '')
    attrsBox.appendChild(chip)
  }

  const outRels = relations?.outgoing || []
  const inRels = relations?.incoming || []
  $('kb-det-rel-count').textContent = 'Wychodzące: ' + outRels.length + ' · Przychodzące: ' + inRels.length

  const rlist = $('kb-det-relations')
  rlist.replaceChildren()
  for (const r of outRels.slice(0, 35)) {
    const li = document.createElement('li')
    const otag = document.createElement('span')
    otag.className = 'origin-tag ' + (r.origin_kind === 'direct' ? 'origin-direct' : 'origin-inferred')
    otag.textContent = r.origin_kind
    const label = document.createElement('span')
    label.textContent = '→ ' + r.relation_type + ': '
    li.append(otag, label)
    if (r.target_entity_id) {
      const btn = document.createElement('button')
      btn.type = 'button'
      btn.className = 'link-btn'
      btn.textContent = (r.target_name || r.target_entity_id) + ' [' + (r.target_category || '') + ']'
      btn.onclick = () => loadKnowledgeEntity(r.target_entity_id)
      li.appendChild(btn)
    } else {
      const sp = document.createElement('span')
      sp.textContent = r.target_ref
      li.appendChild(sp)
    }
    rlist.appendChild(li)
  }
  for (const r of inRels.slice(0, 20)) {
    const li = document.createElement('li')
    const otag = document.createElement('span')
    otag.className = 'origin-tag ' + (r.origin_kind === 'direct' ? 'origin-direct' : 'origin-inferred')
    otag.textContent = r.origin_kind
    const label = document.createElement('span')
    label.textContent = '← ' + r.relation_type + ' od: '
    const btn = document.createElement('button')
    btn.type = 'button'
    btn.className = 'link-btn'
    btn.textContent = r.source_name + ' [' + r.source_category + ']'
    btn.onclick = () => loadKnowledgeEntity(r.source_entity_id)
    li.append(otag, label, btn)
    rlist.appendChild(li)
  }

  $('kb-det-json').textContent = JSON.stringify(
    { normalized: entity.normalized, history: entity.history },
    null,
    2
  )
}

async function triggerKnowledgeImport() {
  $('kb-import').disabled = true
  try {
    const res = await fetch('/knowledge/import', { method: 'POST', headers: { 'X-Panel': '1' } })
    const body = await res.json()
    $('kb-message').textContent = body.message || ''
    await refreshKnowledge(false)
  } catch {
    $('kb-message').textContent = 'Nie udało się uruchomić importu bazy wiedzy.'
  }
}

async function refreshKnowledge(forceSearch) {
  try {
    const res = await fetch('/knowledge/status')
    if (!res.ok) return
    kbStatus = await res.json()
    renderKnowledgeStatus()
    const snapKey = (kbStatus.latest_snapshot?.snapshot_id || 'none') + ':' + (kbStatus.totals?.active_entities || 0)
    if (forceSearch || snapKey !== lastKbSnapshotKey) {
      lastKbSnapshotKey = snapKey
      await runKnowledgeSearch()
    }
  } catch {
    $('kb-import-state').textContent = 'Brak połączenia'
  }
}

$('kb-import').onclick = triggerKnowledgeImport
$('kb-cat-filter').onchange = () => runKnowledgeSearch()
$('kb-search').oninput = () => {
  clearTimeout(kbSearchTimer)
  kbSearchTimer = setTimeout(runKnowledgeSearch, 220)
}

characterAction('list')
refresh()
setInterval(() => {
  refresh()
  if (activeTab === 'kb') refreshKnowledge(false)
}, 3000)

function renderKnowledgeValue(value, label) {
  const item = document.createElement('li')
  if (value !== null && typeof value === 'object') {
    const details = document.createElement('details')
    const summary = document.createElement('summary')
    summary.textContent = value.name || (Array.isArray(value) ? label + ' (' + value.length + ')' : label)
    details.append(summary)
    details.addEventListener('toggle', () => {
      if (!details.open || details.children.length > 1) return
      const children = document.createElement('ul')
      for (const [key, child] of Object.entries(value)) children.append(renderKnowledgeValue(child, key))
      details.append(children)
    })
    item.append(details)
  } else {
    item.textContent = label + ' · ' + (value ?? 'unknown')
    if (typeof value === 'string' && ['from', 'to', 'entity_id'].includes(label) &&
        value.includes(':') && !/^(stat|tag|skill_type|mod_flag|keyword_flag|unique_gem_family):/.test(value)) {
      const button = document.createElement('button')
      button.type = 'button'
      button.textContent = 'Otwórz encję'
      button.addEventListener('click', () => loadKnowledgeEntity(value))
      item.append(' ', button)
    }
  }
  return item
}

$('kb-explore').addEventListener('submit', async event => {
  event.preventDefault()
  const form = event.currentTarget
  const output = $('kb-explore-results')
  const query = new URLSearchParams({
    view: $('kb-explore-view').value,
    subject: $('kb-explore-subject').value.trim(),
    target: $('kb-explore-target').value.trim()
  })
  const button = form.querySelector('button')
  button.disabled = true
  output.textContent = 'Odczyt bazy wiedzy…'
  try {
    const response = await fetch('/knowledge/explore?' + query)
    const result = await response.json()
    if (!response.ok) throw new Error(result.message || 'Nie udało się odczytać danych.')
    const list = document.createElement('ul')
    for (const [key, value] of Object.entries(result)) list.append(renderKnowledgeValue(value, key))
    output.replaceChildren(list)
  } catch (error) {
    output.textContent = error.message
  } finally {
    button.disabled = false
  }
})
