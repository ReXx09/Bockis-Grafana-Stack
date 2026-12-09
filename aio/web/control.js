'use strict';
const $=id=>document.getElementById(id);
const labels={grafana:'Grafana',influxdb:'InfluxDB',telegraf:'Telegraf',loki:'Loki',alloy:'Alloy'};
const states={ready:'Bereit',observed:'Metriken vorhanden',warning:'Warnung',inactive:'Inaktiv',unknown:'Unbekannt'};
async function api(path,body){const options=body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json','X-Bocki-Action':'1'},body:JSON.stringify(body)};const response=await fetch(path,{...options,cache:'no-store'});const data=await response.json();if(!response.ok)throw Error(data.error||`HTTP ${response.status}`);return data}
function cell(row,value,klass){const td=document.createElement('td');td.textContent=value??'—';if(klass)td.className=klass;row.append(td);return td}
function button(text,action){const el=document.createElement('button');el.type='button';el.className='secondary';el.textContent=text;el.addEventListener('click',action);return el}
function note(message){$('notice').textContent=message;$('progress').textContent=message;const log=$('live-log');if(log.textContent==='Noch keine Aktionen.')log.textContent='';log.textContent=(log.textContent+`[${new Date().toLocaleTimeString('de-DE')}] ${message}\n`).split('\n').slice(-200).join('\n')}
let busy=false;let configured=false;let filled=false;let checking=false;
async function run(message,fn){if(busy)return;busy=true;note(message);try{await fn()}catch(err){note('Fehler: '+err.message)}finally{busy=false}}
function view(id){const nav=document.querySelector(`[data-view="${id}"]`);if(!nav)return;for(const b of document.querySelectorAll('[data-view]')){b.classList.toggle('active',b===nav);if(b===nav)b.setAttribute('aria-current','page');else b.removeAttribute('aria-current')}for(const s of document.querySelectorAll('.view-section'))s.classList.toggle('active',s.id===id);$('page-title').textContent=nav.textContent;$('breadcrumb').textContent=nav.textContent.toUpperCase();if(id==='adaptive-view')run('Module laden …',loadAdaptive);if(id==='catalog-view'){run('Dashboards prüfen …',loadCatalog);loadHome();}if(id==='services-view'||id==='setup-view')refreshState().catch(e=>note(e.message));if(id==='overview-view')refreshOverview();if(id==='maintenance-view'){loadBackups().catch(e=>note(e.message));loadSchedule().catch(e=>note(e.message));loadPreflight().catch(e=>note(e.message));loadRecovery().catch(e=>note(e.message))}if(id==='jobs-view')loadJobs().catch(e=>note(e.message));if(id==='inventory-view')loadInventory().catch(e=>note(e.message));if(id==='security-view')loadSecurity().catch(e=>note(e.message));if(id==='monitoring-view'){loadPlus(true).catch(e=>note(e.message));loadLiveAlerts();}if(id==='doctor-view')loadDoctor().catch(e=>note(e.message));if(id==='hardening-view'){loadHardening();loadAudit()}}
for(const el of document.querySelectorAll('[data-view],[data-go]'))el.addEventListener('click',()=>view(el.dataset.view||el.dataset.go));
function theme(value){document.documentElement.dataset.theme=value;$('theme').textContent=value==='light'?'Dark Mode':'Light Mode';try{localStorage.setItem('bocki-theme',value)}catch{}}
try{theme(localStorage.getItem('bocki-theme')==='light'?'light':'dark')}catch{theme('dark')}
$('theme').addEventListener('click',()=>theme(document.documentElement.dataset.theme==='light'?'dark':'light'));
async function refreshOverview(){if(checking)return;checking=true;$('refresh').disabled=true;try{const data=await api('/api/overview');$('version').textContent=data.version;const services=Object.entries(data.services);$('ready-count').textContent=data.docker_available?`${services.filter(([,v])=>v.state==='ready').length} / 4`:'—';$('running-count').textContent=data.docker_available?`${services.filter(([,v])=>/^up|^running$/i.test(v.status)).length} / ${services.length}`:'—';$('data-status').textContent=states[data.services.telegraf.state]||'—';$('module-count').textContent=`${data.adaptive.visible} / ${data.adaptive.total}`;$('module-detail').textContent=data.adaptive.enabled?'Automatik aktiv':'Automatik pausiert';$('checked-at').textContent=new Date(data.checked_at*1000).toLocaleTimeString('de-DE');$('health-rows').replaceChildren();for(const [name,item] of services){const tr=document.createElement('tr');cell(tr,labels[name]);cell(tr,data.docker_available?item.status:'Nicht prüfbar');const td=cell(tr,states[item.state],`state ${item.state}`);const detail=document.createElement('div');detail.className='muted';detail.textContent=item.detail;td.append(detail);cell(tr,item.latency_ms===undefined?'—':`${item.latency_ms} ms`);$('health-rows').append(tr)}if(!busy)$('notice').textContent=data.docker_available?(data.configured?'Manager verbunden · letzte Prüfung '+$('checked-at').textContent:'Noch nicht eingerichtet – bitte Einrichtung öffnen'):'Docker nicht erreichbar – Dienstestatus unbekannt'}catch(e){$('notice').textContent='Status konnte nicht aktualisiert werden: '+e.message;$('checked-at').textContent='Aktualisierung fehlgeschlagen'}finally{checking=false;$('refresh').disabled=false}}
$('refresh').addEventListener('click',refreshOverview);
async function refreshState(){const data=await api('/api/state');configured=data.configured;if(!filled){for(const input of $('setup').elements){if(input.name&&input.type!=='password'&&Object.hasOwn(data.config,input.name))input.value=data.config[input.name]}filled=true}$('services').replaceChildren();for(const [name,item] of Object.entries(data.services)){const tr=document.createElement('tr');cell(tr,labels[name]);const td=cell(tr,'');if(name!=='telegraf'){const a=document.createElement('a');const port=Number(data.config[name+'_port']);a.href=name==='grafana'?'/grafana/':(Number.isInteger(port)&&port>0&&port<=65535?`http://${location.hostname}:${port}/${name==='loki'?'ready':''}`:`/${name}/`);a.target='_blank';a.rel='noopener';a.textContent='Öffnen ↗';td.append(a)}else td.textContent='—';cell(tr,name==='telegraf'?'—':name==='grafana'?'/grafana/':String(data.config[name+'_port']??'—'));cell(tr,item.container+' · '+item.image);cell(tr,data.docker_error?'Nicht prüfbar':item.status);const actions=cell(tr,'','actions');for(const [action,title] of [['start','Start'],['stop','Stopp'],['restart','Neustart'],['update','Image laden'],['logs','Logs']])actions.append(button(title,()=>run(`${labels[name]}: ${title} …`,async()=>{if(action==='logs'){const d=await api(`/api/services/${name}/logs`);$('logs-title').textContent=labels[name];$('logs-content').textContent=d.logs;$('logs-modal').showModal();return}if(!confirm(`${labels[name]}: ${title}?`))return;if(action==='update'){await startJob({kind:'stage-image',service:name});return}const d=await api(`/api/services/${name}/${action}`,{});note(`${labels[name]}: ${d.status}`);await refreshState();await refreshOverview()})));$('services').append(tr)}if(data.docker_error)note('Docker nicht erreichbar');if(data.last_error)$('message').textContent='Letzte Installation fehlgeschlagen.'}
for(const b of document.querySelectorAll('[data-stack-action]'))b.addEventListener('click',()=>{const a=b.dataset.stackAction;if(confirm(`Gesamten Stack ${b.textContent}?`))run('Stack-Aktion läuft …',async()=>{await api('/api/stack/'+a,{});note('Stack-Aktion abgeschlossen.');await refreshState();await refreshOverview()})});
$('setup').addEventListener('submit',e=>{e.preventDefault();run('Konfiguration speichern …',async()=>{const data=await api('/api/setup',Object.fromEntries(new FormData(e.target)));configured=data.configured;for(const i of e.target.querySelectorAll('input[type=password]'))i.value='';const warnings=['grafana','influx'].filter(k=>data[k+'_password_synced']===false);$('message').textContent=warnings.length?'Gespeichert; Passwort-Synchronisierung nicht bestätigt: '+warnings.join(', '):'Konfiguration gespeichert. Bestehende Container werden nicht automatisch neu konfiguriert.';note($('message').textContent);await refreshState()})});
$('install').addEventListener('click',()=>{if(!configured){note('Bitte zuerst die Konfiguration speichern.');return}if(confirm('Fehlende Stack-Dienste installieren?'))run('Installation läuft …',async()=>{const d=await api('/api/install',{});note(`${d.created.length} Dienste erstellt. Bereitschaft separat prüfen.`);await refreshState();await refreshOverview()})});
$('telegraf-load').addEventListener('click',()=>run('Telegraf-Konfiguration laden …',async()=>{$('telegraf-config').value=(await api('/api/config/telegraf')).config;note('Telegraf-Konfiguration geladen.')}));
$('telegraf-save').addEventListener('click',()=>{if(confirm('Telegraf-Konfiguration speichern und neu starten?'))run('Telegraf speichern …',async()=>{await api('/api/config/telegraf',{config:$('telegraf-config').value});note('Telegraf-Konfiguration gespeichert.')})});
let adaptiveLoaded=false;
async function loadAdaptive(save=false){const data=await api('/api/dashboard/v4',save?{enabled:$('adaptive-enabled').checked,layout:$('adaptive-layout').value,modes:Object.fromEntries([...$('adaptive-modules').querySelectorAll('select')].map(e=>[e.dataset.module,e.value]))}:undefined);$('adaptive-enabled').checked=data.enabled;$('adaptive-layout').value=data.layout||'expanded';$('adaptive-modules').replaceChildren();for(const module of data.modules){const tr=document.createElement('tr');cell(tr,module.label);cell(tr,module.status);cell(tr,module.visible?'Sichtbar':'Ausgeblendet');const td=cell(tr,'');const select=document.createElement('select');select.dataset.module=module.key;select.setAttribute('aria-label',module.label+' Modus');for(const [value,label] of [['auto','Automatisch'],['on','An'],['off','Aus']]){const opt=document.createElement('option');opt.value=value;opt.textContent=label;select.append(opt)}select.value=module.mode;td.append(select);$('adaptive-modules').append(tr)}adaptiveLoaded=true;$('adaptive-save').disabled=false;$('adaptive-status').textContent=[data.enabled?'Automatik aktiv':'Automatik pausiert',data.published?'Dashboard veröffentlicht':'Noch nicht veröffentlicht',data.publish_error,...Object.keys(data.errors).map(k=>k+': Datenquelle nicht prüfbar')].filter(Boolean).join(' · ');note('Modulstatus geladen.');if(save)await refreshOverview()}
$('adaptive-save').disabled=true;$('adaptive-load').addEventListener('click',()=>run('Module laden …',loadAdaptive));$('adaptive-save').addEventListener('click',()=>{if(adaptiveLoaded)run('Module synchronisieren …',()=>loadAdaptive(true))});
const jobLabels={'alloy-exchange':'Experimenteller Alloy-Austausch','alloy-candidate':'Alloy-Kandidat isoliert prüfen','deployment-plan':'Wartungsplan sichern','dashboard-archive-batch':'Dashboard-Mehrfacharchivierung','firewall-report':'Firewall-Bericht','energy-report':'Energiebericht','alert-inventory':'Alerting prüfen','doctor':'Stack Doctor','host-dashboard':'Host-Dashboard veröffentlichen','inventory-scan':'Geräte erkennen','scheduled-backup':'Automatische Sicherung','backup':'Sicherung','verify':'Prüfung','restore-modules':'Module wiederherstellen','stage-image':'Image vorbereiten'};
const jobStates={queued:'Wartet',running:'Läuft',succeeded:'Erfolgreich',failed:'Fehler',interrupted:'Unterbrochen'};
let loadingJobs=false;
async function loadJobs(){if(loadingJobs)return;loadingJobs=true;try{const {jobs}=await api('/api/jobs');$('jobs-rows').replaceChildren();for(const j of jobs){const tr=document.createElement('tr');cell(tr,new Date(j.created).toLocaleString('de-DE')+' · '+j.id);cell(tr,jobLabels[j.kind]||j.kind);cell(tr,jobStates[j.status]||j.status,`state ${j.status==='succeeded'?'ready':j.status==='failed'?'inactive':'warning'}`);let detail=j.stage;if(j.result){if(j.result.archive_outcome){detail+=' · '+j.result.archived.length+'/'+j.result.requested+' bestätigt';if(j.result.unconfirmed_uid)detail+=' · nicht bestätigt: '+j.result.unconfirmed_uid;if(j.result.remaining.length)detail+=' · nicht versucht: '+j.result.remaining.join(', ');}if(j.result.exchange_outcome)detail+=' · '+j.result.exchange_outcome+' · Journal '+j.result.journal;if(j.result.isolated_ready)detail+=' · isoliert bereit, kein Austausch';if(j.result.plan_id)detail+=' · Plan '+j.result.plan_id+' · kein Austausch';if(j.result.dashboard_uid)detail+=' · '+j.result.dashboard_uid;if(j.result.hosts!==undefined)detail+=' · '+j.result.hosts+' Hosts';if(j.result.backup_id)detail+=' · Backup '+j.result.backup_id;if(j.result.pruned!==undefined)detail+=' · '+j.result.pruned+' alte Sicherungen entfernt';if(j.result.rollback_backup_id)detail+=' · Vorsicherung '+j.result.rollback_backup_id;if(j.result.service)detail+=' · '+j.result.service+' · '+(j.result.update_available?'neues Image verfügbar':'Image geladen');}cell(tr,detail);$('jobs-rows').append(tr)}if(!jobs.length){const tr=document.createElement('tr');cell(tr,'Noch keine Jobs').colSpan=4;$('jobs-rows').append(tr)}}finally{loadingJobs=false}}
async function startJob(payload){const j=await api('/api/jobs',payload);note('Job angenommen: '+j.id+' · Status im Job-Verlauf');view('jobs-view');await loadJobs()}
async function loadBackups(){const {backups}=await api('/api/backups');$('backup-rows').replaceChildren();for(const b of backups){const tr=document.createElement('tr');cell(tr,(b.created?new Date(b.created).toLocaleString('de-DE')+' · ':'')+b.id);cell(tr,b.invalid?'Manifest unlesbar':`${b.files} Dateien · ${b.grafana_sqlite?'inkl. SQLite':'nur Konfiguration'} · ${{manual:'Manuell',scheduled:'Automatisch',restore:'Vorsicherung'}[b.origin]||'Manuell'}`);const td=cell(tr,'','actions');if(!b.invalid){td.append(button('Prüfen',()=>run('Prüfung anfordern …',()=>startJob({kind:'verify',backup_id:b.id}))));if(b.adaptive)td.append(button('Module zurücksetzen',()=>{if(confirm('Moduleinstellungen aus dieser Sicherung wiederherstellen? Aktuelle Einstellungen werden zuerst gesichert.'))run('Restore anfordern …',()=>startJob({kind:'restore-modules',backup_id:b.id,confirm:true}))}))}$('backup-rows').append(tr)}if(!backups.length){const tr=document.createElement('tr');cell(tr,'Noch keine Sicherungen').colSpan=3;$('backup-rows').append(tr)}}
$('backup').addEventListener('click',()=>run('Sicherung anfordern …',()=>startJob({kind:'backup'})));
$('backup-refresh').addEventListener('click',()=>run('Sicherungen laden …',loadBackups));$('jobs-refresh').addEventListener('click',()=>run('Jobs laden …',loadJobs));$('stage-image').addEventListener('click',()=>run('Image-Download anfordern …',()=>startJob({kind:'stage-image',service:$('stage-service').value})));setInterval(()=>{if($('jobs-view').classList.contains('active'))loadJobs().catch(e=>note(e.message))},2500);
$('clear-log').addEventListener('click',()=>{$('live-log').textContent='Noch keine Aktionen.'});$('logs-close').addEventListener('click',()=>$('logs-modal').close());
refreshState().catch(e=>note(e.message));refreshOverview();setInterval(()=>{if($('overview-view').classList.contains('active')&&!busy)refreshOverview()},30000);

function localTime(value){return value?new Date(value).toLocaleString('de-DE'):'—'}
async function loadSchedule(save=false){const data=await api('/api/backup-schedule',save?{enabled:$('schedule-enabled').checked,interval_hours:Number($('schedule-hours').value),keep:Number($('schedule-keep').value)}:undefined);$('schedule-enabled').checked=data.enabled;$('schedule-hours').value=data.interval_hours;$('schedule-keep').value=data.keep;$('schedule-save').disabled=false;$('schedule-status').textContent=[data.invalid?'Zeitplan beschädigt – deaktiviert, bitte neu speichern':data.enabled?'Aktiv':'Deaktiviert','Nächste Sicherung: '+localTime(data.next_due),'Letzter Erfolg: '+localTime(data.last_success),data.last_error?'Letzter Fehler: '+data.last_error:''].filter(Boolean).join(' · ')}
$('schedule-form').addEventListener('submit',e=>{e.preventDefault();if($('schedule-enabled').checked&&!confirm('Automatische Sicherungen aktivieren? Nach erfolgreicher Sicherung können ältere automatische Sicherungen gemäß Aufbewahrung gelöscht werden.'))return;run('Zeitplan speichern …',async()=>{await loadSchedule(true);note('Backup-Zeitplan gespeichert.')})});
async function loadPreflight(){const {reports}=await api('/api/update-preflight');$('preflight-rows').replaceChildren();for(const r of reports){const tr=document.createElement('tr');cell(tr,labels[r.service]+' · '+localTime(r.checked_at));cell(tr,r.status==='image-pulled'?(r.update_available?'Kandidat verfügbar':'Identisches Image'):r.status==='preparing'?'Vorbereitung / Ergebnis nicht bestätigt':'Fehler');cell(tr,[r.previous_image_id,r.candidate_image_id].filter(Boolean).join(' → ')||'—');cell(tr,r.previous_image_available===undefined?'—':r.previous_image_available?'Ja (zum Prüfzeitpunkt)':'Nein');$('preflight-rows').append(tr)}if(!reports.length){const tr=document.createElement('tr');cell(tr,'Noch keine Update-Berichte').colSpan=4;$('preflight-rows').append(tr)}}
$('preflight-refresh').addEventListener('click',()=>run('Update-Berichte laden …',loadPreflight));

const discoveryStates={recent:'Aktuelle Metriken',stale:'Veraltet',partial:'Teilweise veraltet',unknown:'Nicht prüfbar'};
let hostModuleLabels={},editingHost=null;
let inventoryHosts=[],inventoryPublished=false,hostDashboards={entries:{},invalid:false},inventoryStatus='unknown';
function inventoryTime(t){return t?new Date(t*1000).toLocaleString('de-DE'):'—'}
function renderInventory(){const rows=$('inventory-rows');rows.replaceChildren();const filter=$('inventory-filter').value.toLowerCase();for(const h of inventoryHosts.filter(h=>h.host.toLowerCase().includes(filter))){const tr=document.createElement('tr');const host=cell(tr,h.host);const hint=document.createElement('small');hint.textContent=h.role;hint.className='device-hint';host.append(hint);cell(tr,discoveryStates[h.state],`state ${h.state==='recent'?'ready':h.state==='stale'?'warning':'unknown'}`);cell(tr,inventoryTime(h.last_seen));const modules=cell(tr,'');for(const m of h.modules){const tag=document.createElement('span');tag.className='module-tag '+(m.state==='recent'?'ready':['stale','partial'].includes(m.state)?'warning':'unknown');tag.textContent=m.label;tag.title=discoveryStates[m.state]+' · '+inventoryTime(m.last_seen)+' · '+m.fields.join(', ');modules.append(tag)}const td=cell(tr,'');const managed=Object.hasOwn(hostDashboards.entries,h.host)?hostDashboards.entries[h.host]:null;
if(managed?.published){const a=document.createElement('a');a.textContent='Host öffnen ↗';a.href='/grafana/d/'+encodeURIComponent(managed.uid);a.target='_blank';a.rel='noopener';td.append(a,document.createElement('br'));}
if(managed?.published&&!managed.enabled){const info=document.createElement('small');info.textContent='Synchronisierung pausiert';td.append(info,document.createElement('br'))}
if(managed?.error){const info=document.createElement('small');info.textContent=managed.error;td.append(info,document.createElement('br'))}
if(!hostDashboards.invalid&&inventoryStatus==='ok'&&/^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$/.test(h.host)){td.append(button(managed?.enabled?'Synchronisieren':'Host-Dashboard aktivieren',()=>run('Host-Dashboard anfordern …',()=>startJob({kind:'host-dashboard',host:h.host}))))}
if(managed&&!hostDashboards.invalid)td.append(button('Module einstellen',()=>editHostModes(h.host,managed.uid,managed.modes||{})));
if(managed?.enabled&&!hostDashboards.invalid){td.append(button('Pausieren',()=>run('Host-Dashboard pausieren …',async()=>{await api('/api/inventory/host-dashboard',{host:h.host,enabled:false});await loadInventory()})))}
if(!td.children.length&&inventoryPublished&&h.host!=='$__all'&&h.host!=='All'&&h.modules.some(m=>m.fields.includes('system/uptime'))){const a=document.createElement('a');a.textContent='V4 öffnen ↗';a.href='/grafana/d/bocki-adaptive-v4?'+new URLSearchParams({'var-host':h.host});a.target='_blank';a.rel='noopener';td.append(a)}
if(!td.children.length)td.textContent='—';rows.append(tr)}if(!rows.children.length){const tr=document.createElement('tr');cell(tr,'Keine passenden Hosts erkannt').colSpan=5;rows.append(tr)}}
async function loadInventory(){const data=await api('/api/inventory');hostModuleLabels=data.module_labels||{};inventoryHosts=data.hosts;inventoryPublished=data.dashboard_published;hostDashboards=data.host_dashboards||{entries:{},invalid:false};inventoryStatus=data.status;$('inventory-enabled').checked=data.enabled;$('inventory-save').disabled=data.status==='invalid';$('inventory-scan').disabled=!data.enabled||['invalid','unconfigured'].includes(data.status);$('inventory-total').textContent=data.hosts.length;for(const k of ['recent','stale','unknown'])$('inventory-'+k).textContent=data.hosts.filter(h=>h.state===k).length;$('inventory-status').textContent=[{ok:'Abfrage erfolgreich',unknown:'Abfrage nicht bestätigt',paused:'Erkennung pausiert',unconfigured:'Stack noch nicht konfiguriert',invalid:'Inventar beschädigt'}[data.status],data.scope_changed?'Organisation/Bucket geändert; bisheriges Inventar bis zur erfolgreichen neuen Abfrage ausgeblendet.':'','Letzte erfolgreiche Abfrage: '+inventoryTime(data.checked_at),data.error,hostDashboards.invalid?'Host-Dashboard-Registry beschädigt':''].filter(Boolean).join(' · ');renderInventory();renderHostWatch(data.host_watch)}
$('inventory-filter').addEventListener('input',renderInventory);$('inventory-refresh').addEventListener('click',()=>run('Inventar laden …',loadInventory));$('inventory-form').addEventListener('submit',e=>{e.preventDefault();run('Erkennung konfigurieren …',async()=>{await api('/api/inventory',{enabled:$('inventory-enabled').checked});await loadInventory();note('Erkennungseinstellungen gespeichert.')})});$('inventory-scan').addEventListener('click',()=>run('Erkennung anfordern …',()=>startJob({kind:'inventory-scan'})));
$('agent-form').addEventListener('submit',e=>{e.preventDefault();run('Agent-Vorlage erstellen …',async()=>{$('agent-config').value=(await api('/api/inventory/agent-template',Object.fromEntries(new FormData(e.target)))).config;$('agent-download').disabled=false;note('Agent-Vorlage ohne Zugangsdaten erstellt.')})});$('agent-download').addEventListener('click',()=>{const url=URL.createObjectURL(new Blob([$('agent-config').value],{type:'text/plain'}));const a=document.createElement('a');a.href=url;a.download='telegraf.conf';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)});

const doctorLabels={ok:'Bestätigt',warning:'Warnung',error:'Fehler',unknown:'Nicht prüfbar',info:'Hinweis',skipped:'Übersprungen'};
let doctorReport=null, doctorLoading=false;
async function loadDoctor(){if(doctorLoading)return;doctorLoading=true;try{const data=await api('/api/doctor');doctorReport=data.report;$('doctor-run').disabled=['queued','running'].includes(data.status);$('doctor-export').disabled=!doctorReport;const status=jobStates[data.status]||'Noch keine Diagnose';$('doctor-status').textContent='Letzter Job: '+status+(doctorReport?' · Letzter abgeschlossener Bericht: '+localTime(doctorReport.checked_at)+' · '+doctorReport.summary.info+' Hinweise, '+doctorReport.summary.skipped+' übersprungen':'');for(const k of ['ok','warning','error','unknown'])$('doctor-'+k).textContent=doctorReport?.summary[k]??'—';$('doctor-rows').replaceChildren();for(const c of doctorReport?.checks||[]){const tr=document.createElement('tr');cell(tr,c.title);cell(tr,doctorLabels[c.state]||c.state,'state '+({ok:'ready',error:'inactive',warning:'warning'}[c.state]||'unknown'));cell(tr,c.detail);cell(tr,c.recommendation||'—');$('doctor-rows').append(tr)}}finally{doctorLoading=false}}
$('doctor-refresh').addEventListener('click',()=>run('Diagnosebericht laden …',loadDoctor));
$('doctor-run').addEventListener('click',()=>run('Diagnose anfordern …',async()=>{await api('/api/jobs',{kind:'doctor'});$('doctor-run').disabled=true;await loadDoctor();note('Diagnose angenommen. Ergebnisse erscheinen nach Abschluss.')}));
$('doctor-export').addEventListener('click',()=>{if(!doctorReport)return;const url=URL.createObjectURL(new Blob([JSON.stringify(doctorReport,null,2)+'\n'],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download='bocki-stack-doctor.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)});
setInterval(()=>{if($('doctor-view').classList.contains('active'))loadDoctor().catch(e=>note(e.message))},2500);

let plusLoading=false, plusSettingsLoaded=false;
const formatNumber=(value,digits=3)=>value===null||value===undefined?'—':Number(value).toLocaleString('de-DE',{maximumFractionDigits:digits});
async function loadPlus(fill=false){if(plusLoading)return;plusLoading=true;try{const data=await api('/api/monitoring-plus');if(fill||!plusSettingsLoaded){$('energy-tariff').value=data.settings.tariff??'';plusSettingsLoaded=true}$('energy-save').disabled=data.settings.invalid;const energy=data.energy;const report=energy.report;$('energy-run').disabled=data.settings.invalid||['queued','running'].includes(energy.status);$('energy-status').textContent=(data.settings.invalid?'Tarifdatei ungültig. ':'')+(jobStates[energy.status]||'Noch keine Auswertung')+(report?' · Bericht: '+new Date(report.start*1000).toLocaleString('de-DE')+' – '+new Date(report.end*1000).toLocaleString('de-DE')+' · Tarif: '+(report.tariff===null?'nicht gesetzt':report.tariff+' EUR/kWh')+(report.meters.length?'':' · Keine passenden Zählerdaten'):'');$('energy-rows').replaceChildren();for(const m of report?.meters||[]){const tr=document.createElement('tr');cell(tr,m.host+' / '+m.meter);cell(tr,formatNumber(m.kwh));cell(tr,formatNumber(m.cost_eur,2));cell(tr,formatNumber(100*m.coverage_seconds/(report.end-report.start),1)+' %');cell(tr,m.resets+' / '+m.gaps);cell(tr,({observed:'Weitgehend abgedeckt',partial:'Teilweise abgedeckt',ambiguous:'Mehrdeutige Serie',insufficient:'Zu wenige Daten'})[m.status]||'Unbekannt');$('energy-rows').append(tr)}const alert=data.alerting;const a=alert.report;$('alert-run').disabled=['queued','running'].includes(alert.status);for(const field of ['rules','paused','integrations'])$('alert-'+field).textContent=a?.[field]??'—';$('alert-channels').textContent=a?.channels?Object.entries(a.channels).map(([k,v])=>k+': '+v).join(' · '):'Kontaktintegrationen nicht bestätigt';$('alert-status').textContent=(jobStates[alert.status]||'Noch keine Prüfung')+(a?' · '+new Date(a.checked_at*1000).toLocaleString('de-DE')+(a.rules===null||a.integrations===null?' · Mindestens eine Abfrage nicht bestätigt':' · Konfiguration gelesen'):'')}finally{plusLoading=false}}
$('plus-refresh').addEventListener('click',()=>run('Monitoring-Berichte laden …',()=>loadPlus(true)));
$('energy-form').addEventListener('submit',e=>{e.preventDefault();run('Tarif speichern …',async()=>{await api('/api/energy-settings',{tariff:$('energy-tariff').value});await loadPlus(true);note('Tarif gespeichert. Neuen Bericht für aktualisierte Kosten erstellen.')})});
$('energy-run').addEventListener('click',()=>run('Energiebericht anfordern …',async()=>{await api('/api/jobs',{kind:'energy-report',hours:Number($('energy-hours').value)});$('energy-run').disabled=true;await loadPlus()}));
$('alert-run').addEventListener('click',()=>run('Alerting prüfen …',async()=>{await api('/api/jobs',{kind:'alert-inventory'});$('alert-run').disabled=true;await loadPlus()}));
setInterval(()=>{if($('monitoring-view').classList.contains('active'))loadPlus().catch(e=>note(e.message))},2500);

const securityLabels={actions:'Aktion',families:'IP-Version',directions:'Richtung',interfaces:'Interface',protocols:'Protokoll',blocked_sources:'Blockierte Quell-IP',blocked_ports:'Blockierter Zielport'};
let securityLoading=false;
async function loadSecurity(){if(securityLoading)return;securityLoading=true;try{const data=await api('/api/network-security');const r=data.report;$('security-run').disabled=['queued','running'].includes(data.status);$('security-status').textContent=(jobStates[data.status]||'Noch keine Auswertung')+(r?' · Letzter abgeschlossener Bericht: '+localTime(r.start*1000)+' – '+localTime(r.end*1000)+(r.limit_reached?' · Limit erreicht – möglicherweise unvollständig':r.received===0?' · Keine Logzeilen im Fenster':''):'');for(const k of ['received','parsed','unparsed'])$('security-'+k).textContent=r?.[k]??'—';$('security-rows').replaceChildren();$('security-countries').replaceChildren();for(const [k,label] of Object.entries(securityLabels)){for(const v of r?.counts?.[k]||[]){const tr=document.createElement('tr');cell(tr,label);cell(tr,v.name);cell(tr,v.count);$('security-rows').append(tr)}}let hasGeo=false;for(const [k,label] of [['countries_pass','Erlaubt'],['countries_block','Blockiert']]){for(const v of r?.counts?.[k]||[]){hasGeo=true;const tr=document.createElement('tr');cell(tr,label);cell(tr,v.name);cell(tr,v.count);$('security-countries').append(tr)}}$('security-geo').hidden=!hasGeo}finally{securityLoading=false}}
$('security-refresh').addEventListener('click',()=>run('Firewall-Bericht laden …',loadSecurity));
$('security-run').addEventListener('click',()=>run('Firewall-Bericht anfordern …',async()=>{await api('/api/jobs',{kind:'firewall-report',hours:Number($('security-hours').value)});$('security-run').disabled=true;await loadSecurity();note('Firewall-Bericht angenommen.')}));
setInterval(()=>{if($('security-view').classList.contains('active'))loadSecurity().catch(e=>note(e.message))},2500);

function editHostModes(name,uid,modes){editingHost={name,uid};$('host-mode-name').textContent=name;const fields=$('host-mode-fields');fields.replaceChildren();for(const [key,title] of Object.entries(hostModuleLabels)){const label=document.createElement('label');label.textContent=title;const select=document.createElement('select');select.name=key;for(const [v,t] of [['auto','Automatisch'],['on','An'],['off','Aus']]){const opt=document.createElement('option');opt.value=v;opt.textContent=t;select.append(opt)}select.value=modes[key]||'auto';label.append(select);fields.append(label)}$('host-mode-panel').hidden=false;$('host-mode-panel').scrollIntoView({block:'nearest'})}
$('host-mode-close').addEventListener('click',()=>{$('host-mode-panel').hidden=true;editingHost=null});
$('host-mode-form').addEventListener('submit',e=>{e.preventDefault();const target=editingHost;if(!target)return;const modes=Object.fromEntries(new FormData(e.target));run('Host-Module speichern …',async()=>{await api('/api/inventory/host-modes',{host:target.name,uid:target.uid,modes});$('host-mode-panel').hidden=true;editingHost=null;await loadInventory();note('Host-Module gespeichert. Synchronisierung separat oder automatisch.')})});
$('stack-profile').addEventListener('change',()=>{$('profile-custom').hidden=$('stack-profile').value!=='custom';$('profile-rows').replaceChildren();$('profile-note').textContent=''});
$('profile-form').addEventListener('submit',e=>{e.preventDefault();run('Installationsplan prüfen …',async()=>{const profile=$('stack-profile').value;const payload={profile};if(profile==='custom')payload.services=[...$('profile-custom').querySelectorAll('input:checked')].map(e=>e.value);const data=await api('/api/install-profile/preview',payload);const rows=$('profile-rows');rows.replaceChildren();for(const item of data.services){const tr=document.createElement('tr');cell(tr,labels[item.service]||item.service);cell(tr,item.status);cell(tr,{'keep-outside-profile':'Außerhalb Profil · unverändert','check':'Status prüfen','install-candidate':'Installation vorgesehen','keep':'Beibehalten'}[item.proposal]);rows.append(tr)}$('profile-note').textContent=data.note+(data.optional_integrations.length?' Optionale Integrationen (separat einrichten): '+data.optional_integrations.join(', '):'')})});

async function loadHardening(){
 const b=$('hardening-refresh');b.disabled=true;$('hardening-status').textContent='Prüfung läuft …';
 try{const r=await api('/api/security-center');
 const tokenLabels={'admin-fallback':'Admin-Token als Rückfall','separate-configured':'Separat konfiguriert (ungeprüft)',missing:'Fehlt'};
 $('token-rows').replaceChildren();for(const [name,state] of Object.entries(r.tokens)){const tr=document.createElement('tr');cell(tr,name);cell(tr,tokenLabels[state]||'Unbekannt');$('token-rows').append(tr)}
 $('token-warning').textContent=r.read_write_duplicate?'Warnung: Lese- und Schreibtoken sind identisch.':'Keine identischen Lese-/Schreibwerte erkannt; Rechte nicht geprüft.';
 $('hardening-rows').replaceChildren();for(const s of r.services){const tr=document.createElement('tr');cell(tr,s.service);if(s.status!=='observed'){for(let i=0;i<4;i++)cell(tr,'Nicht prüfbar')}else{cell(tr,s.port_config_known?(s.ports.map(p=>p.port+' · '+({external:'nicht lokal',loopback:'lokal',unknown:'unbekannt'}[p.scope])).join(', ')||'Keine konfiguriert'):'Nicht prüfbar');cell(tr,s.host_network===null?'Nicht prüfbar':s.host_network?'Ja':'Nein');cell(tr,s.socket===null?'Nicht prüfbar':s.socket?'Ja':'Nicht erkannt');cell(tr,s.privileged===null?'Nicht prüfbar':s.privileged?'Ja':'Nein')}$('hardening-rows').append(tr)}
 $('permission-rows').replaceChildren();for(const p of r.permissions){const tr=document.createElement('tr');cell(tr,p.name);cell(tr,({private:'Nur Eigentümer',review:'Prüfen',missing:'Nicht vorhanden',unknown:'Nicht prüfbar'})[p.state]);$('permission-rows').append(tr)}
 $('hardening-status').textContent='Geprüft: '+new Date(r.checked_at*1000).toLocaleString('de-DE');
 }catch(e){$('hardening-status').textContent='Prüfung nicht möglich: '+e.message}finally{b.disabled=false}}
async function loadAudit(){try{const r=await api('/api/audit');$('audit-status').textContent=r.available?'Protokoll verfügbar':'Protokoll beschädigt oder nicht beschreibbar – keine weiteren Einträge';$('audit-rows').replaceChildren();for(const item of r.events){const tr=document.createElement('tr');cell(tr,new Date(item.time*1000).toLocaleString('de-DE'));cell(tr,item.action);cell(tr,item.status);$('audit-rows').append(tr)}}catch(e){$('audit-status').textContent='Protokoll nicht verfügbar: '+e.message}}
$('hardening-refresh').addEventListener('click',loadHardening);$('audit-refresh').addEventListener('click',loadAudit);

const archiveSelection=new Map();
const archiveChoices=new Map();
function syncArchiveSelection(){
  $('catalog-batch').disabled=archiveSelection.size===0;
  $('catalog-batch').textContent='Auswahl archivieren ('+archiveSelection.size+')';
  $('catalog-select-overviews').disabled=![...archiveChoices.keys()].some(uid=>['bocki-all-in-one','bocki-all-in-one-v2'].includes(uid)&&!archiveChoices.get(uid).row.hidden);
}
function clearArchiveSelection(){archiveSelection.clear();for(const x of archiveChoices.values())x.input.checked=false;syncArchiveSelection()}
async function loadCatalog(){
  archiveSelection.clear();archiveChoices.clear();syncArchiveSelection();
  const rows=$('catalog-rows');rows.replaceChildren();$('catalog-status').textContent='Prüfung läuft …';
  try {
    const data=await api('/api/dashboard-catalog');
    for(const d of data.dashboards){
      const tr=document.createElement('tr');tr.dataset.category=d.category;const choice=cell(tr,'');
      if(d.can_archive){const input=document.createElement('input');input.type='checkbox';input.setAttribute('aria-label','Archivieren auswählen: '+d.title+' '+d.uid);choice.append(input);archiveChoices.set(d.uid,{input,row:tr,version:d.version});input.addEventListener('change',()=>{if(input.checked)archiveSelection.set(d.uid,d.version);else archiveSelection.delete(d.uid);syncArchiveSelection()})}
      const td=cell(tr,d.title);const uid=document.createElement('small');uid.className='device-hint';uid.textContent=d.uid;td.append(uid);
      cell(tr,d.folder||'Hauptordner');cell(tr,d.category);
      const action=cell(tr,'','actions');
      if(d.can_archive)action.append(button('Archivieren',()=>{if(confirm('Dashboard '+d.title+' in den Archivordner verschieben? UID und Panels bleiben erhalten. JSON-Vorsicherung wird erstellt.'))run('Archivierung …',async()=>{try{const result=await api('/api/dashboard-catalog/archive',{uid:d.uid,version:d.version,confirm:true});note('Archiviert · Sicherung '+result.backup)}finally{await loadCatalog()}})}));
      if(d.can_organize)action.append(button('Einsortieren',()=>{
        if(confirm(d.title+' nach '+d.target_folder+' verschieben? Ordnerberechtigungen und Alarmverknüpfungen prüfen.'))run('Dashboard einsortieren …',async()=>{try{await api('/api/dashboard-catalog/organize',{uid:d.uid,version:d.version,confirm:true});note('Dashboard einsortiert.')}finally{await loadCatalog()}})
      }));
      if(d.restore_options&&d.restore_options.length){
        const select=document.createElement('select');select.setAttribute('aria-label','Archivsicherung für '+d.uid);
        for(const x of d.restore_options){const option=document.createElement('option');option.value=x.backup;option.textContent=x.title+' · '+(x.folder_uid||'Hauptordner')+' · '+x.backup;select.append(option)}
        action.append(select,button('Aus Archiv zurückholen',()=>{
          const x=d.restore_options.find(o=>o.backup===select.value);
          if(x&&confirm('Zurückholen: '+x.title+' nach '+(x.folder_uid||'Hauptordner')+'? Aktuelle Panels bleiben erhalten. Berechtigungen prüfen.'))run('Archiv-Rückkehr …',async()=>{try{await api('/api/dashboard-catalog/restore',{uid:d.uid,version:d.version,backup:x.backup,confirm:true});note('Dashboard zurückgeholt.')}finally{await loadCatalog()}})
        }));
      }
      rows.append(tr);
    }
    filterCatalog();$('catalog-status').textContent=data.dashboards.length+' Dashboards geprüft'+(data.limit_reached?' · Suchlimit erreicht, Liste möglicherweise unvollständig':'');
  }catch(e){$('catalog-status').textContent='Prüfung nicht möglich: '+e.message;throw e}
}
$('catalog-refresh').addEventListener('click',()=>run('Dashboards prüfen …',loadCatalog));

function filterCatalog(){
  const filter=$('catalog-filter').value;
  for(const row of $('catalog-rows').children){
    const c=row.dataset.category||'';
    const group=c==='Eigene / weitere'?'custom':c.startsWith('Altbestand')||c==='Archiviert'?'legacy':'active';
    row.hidden=filter!=='all'&&filter!==group;
  }
  for(const [uid,x] of archiveChoices){if(x.row.hidden){x.input.checked=false;archiveSelection.delete(uid)}}
  syncArchiveSelection();
}
$('catalog-filter').addEventListener('change',filterCatalog);
let currentHome=null;
async function loadHome(){
  currentHome=null;$('home-set').disabled=true;
  try{
    currentHome=await api('/api/dashboard-home');
    $('home-status').textContent=currentHome.is_homelab?'Homelab ist Organisations-Startseite.':'Aktuelle Startseiten-UID: '+(currentHome.uid||'Grafana-Standard');
    $('home-set').disabled=currentHome.is_homelab;
  }catch(e){$('home-status').textContent='Startseite nicht prüfbar: '+e.message}
}
$('home-refresh').addEventListener('click',loadHome);
$('home-set').addEventListener('click',()=>{
  if(!currentHome||!confirm('Homelab als Standard-Startseite dieser Grafana-Organisation setzen? Die bisherige Einstellung wird lokal gesichert.'))return;
  const expected=currentHome.uid;$('home-set').disabled=true;
  run('Startseite ändern …',async()=>{try{await api('/api/dashboard-home',{confirm:true,expected_uid:expected});note('Organisations-Startseite aktualisiert.')}finally{await loadHome()}});
});

$('migration-preview').addEventListener('click',()=>run('Provisionierung prüfen …',async()=>{
  $('migration-mounts').replaceChildren();$('migration-status').textContent='Prüfung läuft …';
  try{
    const data=await api('/api/dashboard-migration');const c=data.counts;
    $('migration-status').textContent=[c.active+' aktive Dashboards',c.archive_candidates+' archivierbar',c.provisioned_legacy+' dateibasierte Altbestände',c.archived+' archiviert',c.other+' weitere',data.limit_reached?'Suchlimit erreicht':'',data.provider_found?'Provider-Mount erkannt':'Standard-Provider-Mount nicht erkannt',data.message].filter(Boolean).join(' · ');
    for(const mount of data.mounts){const tr=document.createElement('tr');cell(tr,mount.role);cell(tr,mount.source);cell(tr,mount.destination);cell(tr,mount.read_only?'Nur lesen':'Schreiben möglich / prüfen');$('migration-mounts').append(tr)}
  }catch(e){$('migration-status').textContent='Prüfung nicht möglich: '+e.message;throw e}
}));

$('catalog-clear').addEventListener('click',clearArchiveSelection);
$('catalog-select-overviews').addEventListener('click',()=>{
  clearArchiveSelection();
  for(const [uid,x] of archiveChoices){
    if(['bocki-all-in-one','bocki-all-in-one-v2'].includes(uid)&&!x.row.hidden){
      x.input.checked=true;archiveSelection.set(uid,x.version);
    }
  }
  syncArchiveSelection();
});
$('catalog-batch').addEventListener('click',()=>{
  const items=[...archiveSelection].map(([uid,version])=>({uid,version}));
  if(!items.length||!confirm('Vollständiges Backup vorhanden und Ersatz-Dashboards geprüft? '+items.length+' Dashboards archivieren: '+items.map(x=>x.uid).join(', ')+'? Bei einem Fehler wird gestoppt; bereits bestätigte Verschiebungen bleiben erhalten.'))return;
  clearArchiveSelection();
  run('Archivierung anfordern …',()=>startJob({kind:'dashboard-archive-batch',items,confirm:true}));
});

let liveAlertsLoading=false;
async function loadLiveAlerts(){
  if(liveAlertsLoading)return;
  liveAlertsLoading=true;$('alert-live-refresh').disabled=true;
  const keys=['rules','firing','pending','no_data','error','unknown'];
  for(const key of keys)$('live-'+key).textContent='—';
  $('alert-live-status').textContent='Regelzustände werden geprüft …';
  try{
    const r=await api('/api/alert-center');
    if(r.status!=='observed'||!r.counts){$('alert-live-status').textContent='Regelzustände nicht prüfbar. Grafana und Berechtigungen prüfen.';return}
    for(const key of keys)$('live-'+key).textContent=r.counts[key]??'—';
    $('alert-live-status').textContent=new Date(r.checked_at*1000).toLocaleString('de-DE')+' · '+(r.counts.rules===0?'Keine sichtbaren Alarmregeln. In Grafana einrichten.':'Regelzustände gelesen. Nicht als vollständigen Gesundheitsnachweis verwenden.');
  }catch(e){$('alert-live-status').textContent='Regelzustände nicht prüfbar.'}
  finally{liveAlertsLoading=false;$('alert-live-refresh').disabled=false}
}
$('alert-live-refresh').addEventListener('click',loadLiveAlerts);
setInterval(()=>{if(!document.hidden&&$('monitoring-view').classList.contains('active'))loadLiveAlerts()},60000);

async function loadRulePreview(){
  $('rule-rows').replaceChildren();$('rule-status').textContent='Prüfe aktuelle Messfelder und Regelbestand …';
  try{
    const data=await api('/api/alert-rules/preview');
    for(const rule of data.rules){
      const tr=document.createElement('tr');cell(tr,rule.title+' · '+rule.field);
      cell(tr,(rule.operator==='gt'?'> ':'< ')+rule.threshold+' '+rule.unit);
      cell(tr,rule.pending);
      const action=cell(tr,'','actions');
      if(rule.exists)action.textContent='UID vorhanden – unverändert';
      else action.append(button('Pausiert anlegen',()=>{
        if(confirm(rule.title+' als pausierte Regel anlegen? Keine automatische Aktivierung. Grenzwert, Daten und Routing in Grafana prüfen.'))run('Regel anlegen …',async()=>{try{await api('/api/alert-rules/create',{key:rule.key,fingerprint:rule.fingerprint,confirm:true});note('Pausierte Regel bestätigt.')}finally{await loadRulePreview()}})
      }));
      $('rule-rows').append(tr)
    }
    $('rule-status').textContent=data.rules.length?data.rules.length+' passende Vorschläge · keine automatische Aktivierung':'Keine passenden aktuellen Messfelder erkannt.';
  }catch(e){$('rule-status').textContent=e.message;throw e}
}
$('rule-preview').addEventListener('click',()=>run('Alarmvorschläge prüfen …',loadRulePreview));

function renderHostWatch(data){
  const select=$('watch-host'),rows=$('watch-rows');
  select.replaceChildren();rows.replaceChildren();$('watch-add').disabled=true;
  if(!data){$('watch-status').textContent='Nicht prüfbar';return}
  $('watch-status').textContent=data.invalid?'Überwachungsliste beschädigt':(data.source_ok?'Quelle geprüft: ':'Quelle nicht bestätigt: ')+inventoryTime(data.checked_at)+' · '+data.hosts.length+' erwartete Hosts';
  for(const name of data.candidates){const opt=document.createElement('option');opt.value=name;opt.textContent=name;select.append(opt)}
  $('watch-add').disabled=data.invalid||!data.source_ok||!data.candidates.length;
  for(const h of data.hosts){
    const tr=document.createElement('tr');cell(tr,h.host);cell(tr,inventoryTime(h.last_seen));
    cell(tr,({recent:'Lebenszeichen vorhanden',missing:'Lebenszeichen fehlt',unknown:'Nicht prüfbar'})[h.state], 'state '+(h.state==='recent'?'ready':h.state==='missing'?'warning':'unknown'));
    cell(tr,h.minutes+' min');const actions=cell(tr,'','actions');
    const create=button('Pausierte Regel anlegen',()=>{
      if(confirm(h.host+': Heartbeat-Regel pausiert anlegen? Eine vorhandene Regel wird nicht geändert.'))run('Heartbeat-Regel anlegen …',async()=>{await api('/api/host-watch/rule',{host:h.host,minutes:h.minutes,confirm:true});note('Pausierte Heartbeat-Regel angelegt. In Grafana prüfen.')})
    });create.disabled=data.invalid||!data.source_ok||h.state!=='recent';
    const remove=button('Aus Auswahl entfernen',()=>{
      if(confirm(h.host+' aus der erwarteten Host-Liste entfernen? Eine vorhandene Grafana-Regel bleibt bestehen und muss dort separat geprüft werden.'))run('Host-Auswahl speichern …',async()=>{await api('/api/host-watch',{host:h.host,minutes:h.minutes,enabled:false});await loadInventory()})
    });remove.disabled=data.invalid;actions.append(create,remove);rows.append(tr);
  }
}
$('watch-form').addEventListener('submit',e=>{e.preventDefault();run('Host-Auswahl speichern …',async()=>{await api('/api/host-watch',{host:$('watch-host').value,minutes:Number($('watch-minutes').value),enabled:true});await loadInventory()})});
setInterval(()=>{if(!document.hidden&&$('inventory-view').classList.contains('active')&&!busy)loadInventory().catch(e=>note(e.message))},60000);

let deploymentPlan=null;
function resetDeployment(){deploymentPlan=null;$('deployment-save').disabled=true;$('alloy-candidate').disabled=true;$('alloy-exchange').disabled=true;$('alloy-exchange').hidden=true;$('deployment-mounts').replaceChildren();$('deployment-warnings').replaceChildren();$('deployment-status').textContent='Noch nicht geprüft.'}
$('stage-service').addEventListener('change',resetDeployment);
$('deployment-preview').addEventListener('click',()=>run('Wartungsplan prüfen …',async()=>{
  resetDeployment();
  const service=$('stage-service').value;
  try{
    const p=await api('/api/deployment-plan/'+service);
    if($('stage-service').value!==service)return;
    deploymentPlan=p;
    $('deployment-status').textContent=labels[p.service]+' · '+p.platform+' · '+p.network_count+' Netzwerke · '+p.mount_count+' Mounts · Austausch gesperrt';
    for(const mount of p.mounts){const tr=document.createElement('tr');cell(tr,mount.type);cell(tr,mount.destination);cell(tr,mount.writable?'Schreibbar':'Nur lesen / prüfen');$('deployment-mounts').append(tr)}
    for(const warning of p.warnings){const li=document.createElement('li');li.textContent=warning;$('deployment-warnings').append(li)}
    $('deployment-save').disabled=false;$('alloy-candidate').disabled=service!=='alloy';$('alloy-exchange').hidden=!p.experimental_exchange;$('alloy-exchange').disabled=!p.experimental_exchange;
  }catch(e){$('deployment-status').textContent=e.message;throw e}
}));
$('deployment-save').addEventListener('click',()=>{
  if(!deploymentPlan||!confirm('Private Wiederherstellungsdaten und Sicherung erstellen? Enthält Zugangsdaten. Kein Container-Austausch.'))return;
  const p=deploymentPlan;resetDeployment();
  run('Wartungsplan anfordern …',()=>startJob({kind:'deployment-plan',service:p.service,fingerprint:p.fingerprint,confirm:true}));
});

$('alloy-candidate').addEventListener('click',()=>{
  if(!deploymentPlan||deploymentPlan.service!=='alloy'||!confirm('Alloy-Kandidat isoliert starten? Kein Netzwerk, keine produktiven Ports, kein Austausch.'))return;
  const p=deploymentPlan;resetDeployment();run('Isolierte Prüfung anfordern …',()=>startJob({kind:'alloy-candidate',service:'alloy',fingerprint:p.fingerprint,confirm:true}));
});

$('alloy-exchange').addEventListener('click',()=>{
  if(!deploymentPlan||!deploymentPlan.experimental_exchange||!confirm('Alloy im Wartungsfenster austauschen? Externe Sicherung vorhanden, keine parallelen Docker-Aktionen? UDP-Logverlust möglich. Original und Journal bleiben erhalten.'))return;
  const p=deploymentPlan;resetDeployment();run('Experimentellen Austausch anfordern …',()=>startJob({kind:'alloy-exchange',service:'alloy',fingerprint:p.fingerprint,confirm:true}));
});

async function loadRecovery(){
  $('recovery-rows').replaceChildren();$('recovery-status').textContent='Prüfe Journal und Docker …';
  try{
    const r=await api('/api/alloy-recovery');
    $('recovery-status').textContent=r.status==='empty'?'Kein Austauschjournal vorhanden.':(r.status==='observed'?'Containerliste gelesen':'Nicht vollständig prüfbar')+' · weiterer Austausch gesperrt.';
    const states={running:'Läuft',stopped:'Gestoppt',absent:'Nicht in Containerliste',unrecorded:'ID nicht aufgezeichnet',unknown:'Nicht prüfbar',mismatch:'Identität abweichend'};
    function containerText(c){return c?[states[c.state]||'Nicht prüfbar',c.role,c.restart_policy,c.id].filter(Boolean).join(' · '):'—'}
    for(const j of r.journals){
      const tr=document.createElement('tr');cell(tr,[j.journal,j.phase].filter(Boolean).join(' · ')||'Ungültiges Journal');
      cell(tr,containerText(j.original));cell(tr,containerText(j.candidate));
      const labels={'original-observed':'Original aktiv beobachtet','replacement-observed':'Kandidat aktiv, Original erhalten','manual-review':'Manuelle Prüfung erforderlich','invalid-journal':'Journal ungültig'};
      cell(tr,[labels[j.observation],j.backup_id?'Backup '+j.backup_id:'',...(j.differences||[])].filter(Boolean).join(' · '));$('recovery-rows').append(tr);
    }
  }catch(e){$('recovery-status').textContent='Journal nicht prüfbar; keine Freigabe.';throw e}
}
$('recovery-refresh').addEventListener('click',()=>run('Wiederherstellung prüfen …',loadRecovery));
