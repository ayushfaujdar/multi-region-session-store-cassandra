"""Single-page live dashboard served at `/`.

Dark modern UI wired to the real API: create/list/delete sessions,
kill/restore region dc1, watch failover to dc2. No fake buttons —
every control calls the Flask endpoints in api.py.
"""

DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Multi-Region Fault-Tolerant Session Store — INT312</title>
<style>
  :root{--bg:#0b1020;--card:#141b33;--card2:#1a2342;--line:#26315c;
        --text:#e8ecf8;--muted:#93a0c4;--accent:#6c8cff;--accent2:#38e1c6;
        --green:#2ee59d;--red:#ff5d73;--amber:#ffb454}
  *{box-sizing:border-box}
  body{margin:0;font-family:Inter,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
       background:radial-gradient(1000px 500px at 80% -10%,#1d2a5e 0,var(--bg) 55%);
       color:var(--text);min-height:100vh}
  .wrap{max-width:1080px;margin:0 auto;padding:28px 18px 40px}
  header h1{font-size:clamp(22px,4vw,34px);margin:0 0 6px;line-height:1.15}
  header h1 .grad{background:linear-gradient(90deg,var(--accent),var(--accent2));
       -webkit-background-clip:text;background-clip:text;color:transparent}
  .credit{color:var(--muted);font-size:14px;margin:0 0 22px}
  .stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin-bottom:14px}
  .stat{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px 16px}
  .stat .n{font-size:28px;font-weight:700}
  .stat .l{color:var(--muted);font-size:12px;text-transform:uppercase;letter-spacing:.08em;margin-top:2px}
  .regions{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px;margin-bottom:14px}
  .region{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px}
  .region.down{border-color:#5c2635;background:#221426}
  .region h3{margin:0 0 4px;font-size:17px;display:flex;align-items:center;gap:9px}
  .dot{width:11px;height:11px;border-radius:50%;background:var(--green);
       box-shadow:0 0 10px var(--green)}
  .down .dot{background:var(--red);box-shadow:0 0 10px var(--red)}
  .region p{color:var(--muted);font-size:13px;margin:4px 0 12px}
  .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:12px;align-items:start}
  .card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px}
  .card h2{font-size:16px;margin:0 0 12px}
  label{display:block;font-size:12px;color:var(--muted);margin:10px 0 4px;
        text-transform:uppercase;letter-spacing:.06em}
  input,select{width:100%;padding:10px 12px;border-radius:9px;border:1px solid var(--line);
       background:var(--card2);color:var(--text);font-size:14px}
  button{cursor:pointer;border:0;border-radius:9px;padding:10px 16px;font-size:14px;
       font-weight:600;background:linear-gradient(90deg,var(--accent),#8a6cff);color:#fff}
  button:hover{filter:brightness(1.12)}
  button.danger{background:linear-gradient(90deg,#ff5d73,#ff8a5d)}
  button.ghost{background:transparent;border:1px solid var(--line);color:var(--text)}
  button.small{padding:6px 11px;font-size:12px}
  .full{width:100%;margin-top:14px}
  .sess{border:1px solid var(--line);border-radius:11px;padding:11px 13px;margin-bottom:9px;
        background:var(--card2)}
  .sess .top{display:flex;justify-content:space-between;align-items:center;gap:8px}
  .sess b{font-size:15px}
  .sess .meta{color:var(--muted);font-size:12px;margin-top:4px;word-break:break-all;line-height:1.5}
  .badge{font-size:11px;font-weight:700;padding:3px 9px;border-radius:99px;
         background:#173a33;color:var(--accent2);white-space:nowrap}
  .badge.dc2{background:#3a2c17;color:var(--amber)}
  .token{font-family:ui-monospace,Menlo,monospace;font-size:11px;background:#0d1430;
         border:1px dashed var(--line);border-radius:8px;padding:8px;margin-top:8px;
         word-break:break-all;color:var(--accent2)}
  .empty{color:var(--muted);font-size:14px;padding:8px 0}
  #log{font-family:ui-monospace,Menlo,monospace;font-size:12px;line-height:1.7;
       max-height:220px;overflow:auto;color:var(--muted)}
  #log .t{color:#5f6f9e}
  footer{color:var(--muted);font-size:12px;margin-top:20px;line-height:1.6}
  code{color:var(--accent2)}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <h1>Multi-Region Fault-Tolerant <span class="grad">Session Store</span> — INT312</h1>
    <p class="credit">Ayush Kumar · Registration 12417634 · Section K4EM002 · Big Data Fundamentals (Apache Cassandra)</p>
  </header>

  <section class="stats">
    <div class="stat"><div class="n" id="st-total">–</div><div class="l">Total sessions</div></div>
    <div class="stat"><div class="n" id="st-dc1">–</div><div class="l">Sessions in dc1</div></div>
    <div class="stat"><div class="n" id="st-dc2">–</div><div class="l">Sessions in dc2</div></div>
    <div class="stat"><div class="n" id="st-fo">–</div><div class="l">Failovers served</div></div>
  </section>

  <section class="regions">
    <div class="region" id="reg-dc1">
      <h3><span class="dot"></span> Region dc1 <span class="badge">PRIMARY</span></h3>
      <p id="reg-dc1-info">Checking…</p>
      <button class="danger small" id="btn-kill" onclick="regionCtl('dc1','kill')">💥 Kill dc1</button>
      <button class="ghost small" id="btn-restore" onclick="regionCtl('dc1','restore')" style="display:none">↩ Restore dc1</button>
    </div>
    <div class="region" id="reg-dc2">
      <h3><span class="dot"></span> Region dc2 <span class="badge dc2">REPLICA / FAILOVER</span></h3>
      <p id="reg-dc2-info">Checking…</p>
      <button class="ghost small" onclick="pingRegions()">Refresh status</button>
    </div>
  </section>

  <div class="grid">
    <section class="card">
      <h2>🔐 Create session (login)</h2>
      <label>User ID</label>
      <input id="f-user" value="ayush" autocomplete="off">
      <label>Device</label>
      <input id="f-device" value="MacBook / Chrome" autocomplete="off">
      <label>TTL (session lifetime)</label>
      <select id="f-ttl">
        <option value="300">5 minutes</option>
        <option value="3600" selected>1 hour</option>
        <option value="86400">24 hours</option>
      </select>
      <button class="full" onclick="createSession()">Create session</button>
      <div id="created"></div>
    </section>

    <section class="card">
      <h2>🗂 Live sessions</h2>
      <div id="sessions"><div class="empty">Loading…</div></div>
    </section>

    <section class="card">
      <h2>📡 Event log</h2>
      <div id="log"></div>
    </section>
  </div>

  <footer>
    Demo mode: regions are in-memory stores modelling Cassandra's
    <code>NetworkTopologyStrategy</code> replication (RF=2 per DC) and
    <code>LOCAL_QUORUM</code> failover; state may reset on a cold start.
    Production runs the same code against a real two-region Cassandra
    cluster via <code>docker-compose.yml</code> in the
    <a href="https://github.com/ayushfaujdar/multi-region-session-store-cassandra"
       style="color:var(--accent)">GitHub repo</a>.
    Only the SHA-256 hash of each token is stored — the raw token is shown once.
  </footer>
</div>

<script>
const $ = id => document.getElementById(id);
const tokens = {};  // session_id -> raw token, this page only

function log(msg){
  const t = new Date().toLocaleTimeString();
  $("log").insertAdjacentHTML("afterbegin",
    `<div><span class="t">${t}</span> ${msg}</div>`);
}
async function api(path, opts={}){
  const r = await fetch(path, {headers:{"Content-Type":"application/json"}, ...opts});
  const body = await r.json().catch(()=>({}));
  if(!r.ok) throw new Error(body.error || ("HTTP "+r.status));
  return body;
}
function badge(region){
  return `<span class="badge ${region==="dc2"?"dc2":""}">served by ${region||"?"}</span>`;
}

async function refresh(){
  try{
    const st = await api("/regions/status");
    $("st-total").textContent = st.total_sessions;
    $("st-dc1").textContent = st.regions.dc1.sessions;
    $("st-dc2").textContent = st.regions.dc2.sessions;
    $("st-fo").textContent = st.failovers_served;
    for(const dc of ["dc1","dc2"]){
      const r = st.regions[dc];
      $("reg-"+dc).classList.toggle("down", !r.available);
      $("reg-"+dc+"-info").textContent = r.available
        ? `🟢 Online · ${r.sessions} session(s) stored · LOCAL_QUORUM`
        : `🔴 DOWN — simulated region outage · ${r.sessions} session(s) unreachable here`;
    }
    $("btn-kill").style.display = st.regions.dc1.available ? "" : "none";
    $("btn-restore").style.display = st.regions.dc1.available ? "none" : "";
  }catch(e){ log("⚠️ status: "+e.message); }

  try{
    const list = await api("/sessions");
    $("sessions").innerHTML = list.length ? list.map(s=>`
      <div class="sess">
        <div class="top"><b>${esc(s.user_id)}</b>${badge(s.served_by)}</div>
        <div class="meta">${esc(s.device)} · expires ${new Date(s.expires_at).toLocaleTimeString()}<br>${s.session_id}</div>
        ${tokens[s.session_id] ? `<div class="token">token (shown once): ${tokens[s.session_id]}</div>` : ""}
        <div style="margin-top:9px;display:flex;gap:8px">
          <button class="ghost small" onclick="readSession('${s.session_id}')">Read</button>
          <button class="danger small" onclick="deleteSession('${s.session_id}','${esc(s.user_id)}')">Logout</button>
        </div>
      </div>`).join("")
      : `<div class="empty">No live sessions yet — create one 👈</div>`;
  }catch(e){
    $("sessions").innerHTML = `<div class="empty">⚠️ ${e.message}</div>`;
  }
}
function esc(x){const d=document.createElement("div");d.textContent=x??"";return d.innerHTML;}

async function createSession(){
  try{
    const s = await api("/sessions",{method:"POST",body:JSON.stringify({
      user_id:$("f-user").value.trim(), device:$("f-device").value.trim(),
      ttl_seconds:Number($("f-ttl").value)})});
    tokens[s.session_id]=s.token;
    $("created").innerHTML =
      `<div class="token">✅ created · served by <b>${s.served_by}</b><br>token (once): ${s.token}</div>`;
    log(`✅ session created for <b>${esc(s.user_id)}</b> — served by <b>${s.served_by}</b>`);
  }catch(e){ log("⚠️ create failed: "+e.message); }
  refresh();
}
async function readSession(id){
  try{
    const s = await api("/sessions/"+id);
    log(`📖 read <b>${esc(s.user_id)}</b> — served by <b>${s.served_by}</b>`);
  }catch(e){ log("⚠️ read failed: "+e.message); }
  refresh();
}
async function deleteSession(id,user){
  try{
    const r = await api("/sessions/"+id,{method:"DELETE"});
    delete tokens[id];
    log(`🚪 logout <b>${esc(user)}</b> — served by <b>${r.served_by}</b>`);
  }catch(e){ log("⚠️ logout failed: "+e.message); }
  refresh();
}
async function regionCtl(dc,action){
  try{
    await api(`/regions/${dc}/${action}`,{method:"POST"});
    log(action==="kill"
      ? `💥 <b>${dc} killed</b> — new requests fail over to dc2`
      : `↩ <b>${dc} restored</b> — replication converges again`);
  }catch(e){ log("⚠️ "+e.message); }
  refresh();
}
function pingRegions(){ log("🔄 status refreshed"); refresh(); }

log("🚀 dashboard loaded — try: create a session, kill dc1, create another");
refresh();
setInterval(refresh, 8000);
</script>
</body>
</html>
"""
