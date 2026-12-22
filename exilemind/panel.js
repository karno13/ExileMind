const $ = id => document.getElementById(id)
const search = document.querySelector('input')
const actions = ['run','stop','resume','report']
const number = n => n == null ? 'unknown' : n.toLocaleString('pl-PL',{maximumFractionDigits:2})
const clock = n => [Math.floor(n/3600), Math.floor(n/60)%60, Math.floor(n)%60]
  .map(x=>String(x).padStart(2,'0')).join(':')
let data, pending = false

function table(){
  const body = document.querySelector('tbody')
  body.replaceChildren()
  const base = data?.rows.find(r=>r.is_baseline)?.combined_dps
  for(const r of data?.rows || []){
    if(!r.is_baseline && !r.candidate_label.toLowerCase().includes(search.value.toLowerCase())) continue
    const row = body.insertRow()
    row.insertCell().textContent = r.is_baseline ? 'Baza' : r.candidate_label
    row.insertCell().textContent = number(r.combined_dps)
    const delta = row.insertCell()
    const pct = base ? 100*(r.combined_dps/base-1) : null
    delta.textContent = pct == null ? 'unknown' : (pct>0?'+':'')+number(pct)+'%'
    delta.className = pct>0?'gain':pct<0?'loss':''
    row.insertCell().textContent = number(r.mana_per_sec)
    row.insertCell().textContent = number(r.total_ehp)
  }
  $('empty').textContent = !body.rows.length ? 'Brak wyników.' :
    search.value && !body.querySelector('tr:nth-child(2)') && base ? 'Brak pasujących wariantów.' :
    'Baza i maksymalnie 10 najlepszych wariantów według Combined DPS.'
}
search.oninput = table

function render(){
  const {run:r, jobs:j, best_variant:b, busy, active_process, stop_requested} = data
  const states = {completed:'Zakończono',stopped:'Wstrzymano',paused:'Pauza',failed:'Błąd',running:'Przerwano'}
  $('state').textContent = busy ? (stop_requested?'Zatrzymywanie':'Obliczenia') :
    data.exit_code ? 'Błąd · sprawdź local/panel.log' : states[r?.status] || r?.status || 'Gotowy'
  $('version').textContent = 'PoB2  /  '+(r?.pob_version ?? 'unknown')
  $('score').textContent = number(b?.combined_dps)
  $('winner').textContent = b?.candidate_label ?? 'Brak pomiaru'
  $('time').textContent = r ? clock(r.elapsed_seconds)+' / '+clock(r.budget_seconds) : '—'
  document.querySelector('progress').value = r?.budget_seconds ? r.elapsed_seconds/r.budget_seconds : 0
  $('saved').textContent = r ? 'Ostatni zapis · '+new Date(r.updated_utc).toLocaleString('pl-PL') : ''
  $('jobs').textContent = j ? ['Gotowe '+j.done,'Oczekujące '+j.queued,'W toku '+j.leased,
    'Nieprawidłowe '+j.invalid,'Nieobsługiwane '+j.unsupported,'Błędy '+j.failed].join('   ·   ') : 'Brak zadań'
  $('session').textContent = r?.run_id ?? 'Wybierz czas i rozpocznij pierwszą sesję.'
  $('run').disabled = busy
  $('stop').disabled = !active_process || stop_requested
  $('resume').disabled = busy || !['stopped','paused','running','failed'].includes(r?.status)
  $('report').disabled = busy || !r
  table()
}

async function refresh(action){
  if(pending) return
  if(action==='run' && !$('resume').disabled && !confirm('Rozpocząć nową sesję zamiast wznowienia ostatniej?')) return
  pending = true
  if(action) actions.forEach(id=>$(id).disabled=true)
  try {
    if(action){
      const res = await fetch('/'+action,{method:'POST',headers:{'X-Panel':'1','X-Budget':$('budget').value}})
      $('message').textContent = (await res.json()).message || 'Odmowa dostępu'
    }
    const res = await fetch('/status')
    if(!res.ok) throw Error()
    data = await res.json()
    render()
  } catch {
    $('state').textContent = 'Brak aktualnych danych'
    actions.forEach(id=>$(id).disabled=true)
  } finally { pending=false }
}
actions.forEach(id=>$(id).onclick=()=>refresh(id))
refresh()
setInterval(()=>refresh(),3000)
