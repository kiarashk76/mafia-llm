/* App: setup -> create game -> connect WS -> fold events -> render. */
(function () {
  const S = {
    gameId: null, ws: null, viewer: "god", myView: null, isGod: true,
    players: [], alive: new Set(), roles: {}, mafiaIds: new Set(), headMafia: null,
    day: 1, phase: "setup", currentSpeaker: null, speakerText: "", speakerMode: null,
    challenge: null, reactions: {}, beliefs: {}, strikes: {},
    mafiaOut: 0, citizenOut: 0, selected: null, banner: "Waiting to start…",
    seats: [], replay: false, night: {},
  };
  const $ = id => document.getElementById(id);
  const nameOf = id => { const p = S.players.find(x => x.id === id); return p ? p.name : id; };

  Table.init($("table"), id => { S.selected = id; Panels.renderSide(S); render(); });

  // ---------------- setup ----------------
  function buildSeatPicker() {
    const n = parseInt($("su-players").value, 10);
    const g = $("su-seats"); g.innerHTML = "";
    for (let i = 0; i < n; i++) {
      const l = document.createElement("label");
      l.innerHTML = `<input type="checkbox" value="${i}"> seat ${i}`;
      g.appendChild(l);
    }
  }
  $("su-players").addEventListener("change", buildSeatPicker);
  buildSeatPicker();

  async function refreshReplayList() {
    try {
      const { logs } = await fetch("/api/logs").then(r => r.json());
      const sel = $("su-replay-list");
      sel.innerHTML = `<option value="">— saved logs —</option>` +
        logs.map(l => `<option value="${l.name}">${l.name} (${Math.round(l.size / 1024)} kB)</option>`).join("");
    } catch (e) {}
  }
  refreshReplayList();
  $("su-replay-go").onclick = async () => {
    const f = $("su-replay-file").files[0];
    let text = null;
    if (f) text = await f.text();
    else if ($("su-replay-list").value) text = await fetch("/api/logs/" + $("su-replay-list").value).then(r => r.text());
    if (!text) { $("su-status").textContent = "Pick a saved log or upload a .jsonl file."; return; }
    $("setup").classList.add("hidden");
    startReplay(text);
  };

  $("su-create").onclick = async () => {
    $("su-status").textContent = "Creating…";
    const players = parseInt($("su-players").value, 10);
    const human = Array.from($("su-seats").querySelectorAll("input:checked")).map(x => +x.value);
    const body = {
      players, model: $("su-model").value.trim() || "gemini-2.5-flash-lite",
      reaction_policy: $("su-react").value, seed: parseInt($("su-seed").value, 10) || 1,
      human_seats: human,
    };
    let res;
    try { res = await fetch("/api/game", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).then(r => r.json()); }
    catch (e) { $("su-status").textContent = "Failed: " + e; return; }
    S.gameId = res.game_id; S.seats = res.seats;
    populateViewer(human);
    $("setup").classList.add("hidden");
    connect(human.length ? ("p" + human[0]) : "god");
  };

  function populateViewer(humanSeats) {
    const sel = $("viewer"); sel.innerHTML = "";
    const god = document.createElement("option"); god.value = "god"; god.textContent = "God (see all)"; sel.appendChild(god);
    S.seats.forEach(s => {
      const o = document.createElement("option"); o.value = s.id;
      o.textContent = `${s.name} (${s.controller})${humanSeats.includes(s.seat) ? " — you" : ""}`;
      sel.appendChild(o);
    });
    sel.value = humanSeats.length ? ("p" + humanSeats[0]) : "god";
    sel.onchange = () => connect(sel.value);
  }

  // ---------------- websocket ----------------
  function connect(viewer) {
    if (S.ws) { try { S.ws.close(); } catch (e) {} }
    rpPause();
    resetState(); S.replay = false;
    S.viewer = viewer; S.isGod = viewer === "god"; S.myView = S.isGod ? null : viewer;
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws/${S.gameId}?viewer=${encodeURIComponent(viewer)}`);
    S.ws = ws;
    ws.onmessage = ev => handle(JSON.parse(ev.data));
    ws.onclose = () => log({ cls: "sys", html: "— disconnected —" });
  }
  function resetState() {
    Object.assign(S, { players: [], alive: new Set(), roles: {}, mafiaIds: new Set(), headMafia: null,
      day: 1, phase: "setup", currentSpeaker: null, speakerText: "", speakerMode: null, challenge: null,
      reactions: {}, beliefs: {}, strikes: {}, mafiaOut: 0, citizenOut: 0, selected: null, night: {} });
    $("log").innerHTML = "";
  }
  function send(o) { if (S.ws && S.ws.readyState === 1) S.ws.send(JSON.stringify(o)); }

  // ---------------- replay player (client-side, from a saved JSONL) ----------------
  const RP = { events: [], i: 0, timer: null, playing: false, delay: 0.6 };
  function startReplay(text) {
    if (S.ws) { try { S.ws.close(); } catch (e) {} S.ws = null; }
    resetState();
    S.replay = true; S.isGod = true; S.viewer = "god"; S.myView = null;
    RP.events = text.split("\n").filter(s => s.trim()).map(l => { try { return JSON.parse(l); } catch (e) { return null; } }).filter(Boolean);
    RP.i = 0; RP.delay = parseFloat($("speed").value) || 0.6;
    log({ cls: "sys", html: `Replaying ${RP.events.length} events — use ▶ / ⏸ / ⏭ / speed.` });
    render();
    rpPlay();
  }
  function rpPlay() { RP.playing = true; rpLoop(); }
  function rpLoop() {
    if (!RP.playing || RP.i >= RP.events.length) { RP.playing = false; return; }
    rpStep();
    RP.timer = setTimeout(rpLoop, Math.max(150, RP.delay * 1000));
  }
  function rpStep() {
    if (RP.i >= RP.events.length) return;
    fold(RP.events[RP.i++]); render(); Panels.renderSide(S);
  }
  function rpPause() { RP.playing = false; clearTimeout(RP.timer); }

  // ---------------- controls (branch live vs replay) ----------------
  $("btn-start").onclick = () => send({ kind: "start" });
  $("btn-pause").onclick = () => S.replay ? rpPause() : send({ kind: "control", action: "pause" });
  $("btn-step").onclick = () => S.replay ? (rpPause(), rpStep()) : send({ kind: "control", action: "step" });
  $("btn-resume").onclick = () => S.replay ? (!RP.playing && rpPlay()) : send({ kind: "control", action: "resume" });
  $("speed").oninput = e => { const v = parseFloat(e.target.value); RP.delay = v; if (!S.replay) send({ kind: "control", action: "speed", value: v }); };
  $("btn-new").onclick = () => { rpPause(); refreshReplayList(); $("setup").classList.remove("hidden"); };
  $("btn-download").onclick = async () => {
    if (!S.gameId) return;
    const text = await fetch(`/api/game/${S.gameId}/log`).then(r => r.text());
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([text], { type: "application/x-ndjson" }));
    a.download = `mafia_${S.gameId}.jsonl`; a.click();
  };

  // ---------------- message handling ----------------
  function handle(msg) {
    if (msg.kind === "action_request") {
      Panels.showAction(msg, nameOf, payload => send({ kind: "action_response", request_id: msg.request_id, payload: payload || {} }));
      return;
    }
    if (msg.kind === "event") { fold(msg); render(); Panels.renderSide(S); }
  }

  function fold(ev) {
    const p = ev.payload, t = ev.type;
    switch (t) {
      case "game_started":
        S.players = p.roster.map(r => ({ ...r }));
        S.alive = new Set(S.players.map(x => x.id));
        log({ cls: "sys", html: `Game started — ${p.n_players} players: ${JSON.stringify(p.roles_in_play)}` });
        break;
      case "role_assigned":
        S.roles[p.player] = p.role;
        if (p.side === "mafia" || ["mafia", "godfather"].includes(p.role)) S.mafiaIds.add(p.player);
        break;
      case "phase_changed":
        S.phase = p.phase; S.day = p.day;
        S.currentSpeaker = null; S.speakerText = ""; S.challenge = null; S.reactions = {};
        if (p.phase === "day_discussion") log({ cls: "day", html: `———— DAY ${p.day} ————` });
        if (p.phase === "night") { S.night = {}; log({ cls: "night", html: `···· NIGHT ${p.day} ····` }); }
        if (p.phase === "day_defense") log({ cls: "vote", html: `Defense: ${(p.defendants||[]).map(nameOf).join(", ")}` });
        break;
      case "speaking_order":
        S.banner = "Order: " + (p.order || []).map(nameOf).join(" → ");
        break;
      case "turn_started":
        S.currentSpeaker = p.speaker; S.speakerMode = p.mode; S.speakerText = ""; S.reactions = {};
        if (p.mode !== "challenge") S.challenge = null;
        break;
      case "challenge_granted":
        S.challenge = { challenger: p.challenger, speaker: p.speaker };
        log({ cls: "challenge", html: `⚔ ${nameOf(p.challenger)} challenges ${nameOf(p.speaker)}` });
        break;
      case "speech":
        S.currentSpeaker = p.speaker; S.speakerText = p.text; S.speakerMode = p.mode; S.reactions = {};
        log({ who: nameOf(p.speaker) + ` (${p.mode})`, html: esc(p.text) });
        break;
      case "defense":
        S.currentSpeaker = p.speaker; S.speakerText = p.text; S.speakerMode = "defense"; S.reactions = {};
        log({ cls: "defense", who: "🛡 " + nameOf(p.speaker), html: esc(p.text) });
        break;
      case "reaction": {
        const r = S.reactions[p.by] || (S.reactions[p.by] = { up: 0, down: 0 });
        if (p.value > 0) r.up++; else r.down++;
        break;
      }
      case "accusation_result":
        log({ cls: "vote", html: `▶ Accusation (need ${p.threshold}) → defense: ${(p.to_defense||[]).map(nameOf).join(", ") || "nobody"}` });
        break;
      case "final_result":
        (p.eliminated || []).forEach(id => S.alive.delete(id));
        log({ cls: "vote", html: `▶ Final vote (need ${p.threshold}) → eliminated: ${(p.eliminated||[]).map(nameOf).join(", ") || "nobody"}` });
        break;
      case "dawn":
        S.mafiaOut = p.mafia_out; S.citizenOut = p.citizen_out;
        (p.night_victims || []).forEach(id => S.alive.delete(id));
        if ((p.night_victims || []).length) log({ cls: "death", html: `☀ Dawn: ${p.night_victims.map(nameOf).join(", ")} died in the night.` });
        else if (p.saved) log({ cls: "sys", html: "☀ Dawn: quiet night — the doctor saved the target." });
        else log({ cls: "sys", html: "☀ Dawn: nobody died." });
        log({ cls: "sys", html: `  out so far → mafia ${p.mafia_out}, citizens ${p.citizen_out} (who is who: hidden)` });
        break;
      case "mafia_chat":
        log({ cls: "mafia", html: `🔪 ${nameOf(p.speaker)}: ${esc(p.text)}${p.proposed_target ? " (→ " + nameOf(p.proposed_target) + ")" : ""}` });
        break;
      case "mafia_kill_choice":
        S.night.mafiaKill = { target: p.target };
        log({ cls: "mafia", html: `🔪 mafia target: ${nameOf(p.target)} [${p.decided_by}]` });
        break;
      case "head_mafia_changed":
        S.headMafia = p.new_head; log({ cls: "mafia", html: `👑 head mafia: ${nameOf(p.new_head)}` });
        break;
      case "detective_query":
        S.night.detective = Object.assign({}, S.night.detective, { target: p.target });
        break;
      case "detective_result":
        S.night.detective = { target: p.target, result: p.is_mafia_aligned };
        log({ cls: "detective", html: `🔎 detective checked ${nameOf(p.target)} → ${p.is_mafia_aligned ? "MAFIA-aligned" : "clean"}` });
        break;
      case "doctor_save":
        S.night.doctor = { target: p.target };
        log({ cls: "doctor", html: `⛑ doctor protects ${nameOf(p.target)}` });
        break;
      case "role_claim_violation":
        S.strikes[p.player] = p.strike;
        log({ cls: "death", html: `⚠ ${nameOf(p.player)} claimed a role (${p.claimed_role}) — ${p.kicked ? "KICKED" : "strike " + p.strike}` });
        break;
      case "player_kicked":
        S.alive.delete(p.player); log({ cls: "death", html: `⛔ ${nameOf(p.player)} kicked` });
        break;
      case "belief_updated":
        S.beliefs[p.player] = p.belief;
        break;
      case "game_over":
        Object.assign(S.roles, p.final_roles);
        Object.entries(p.final_roles).forEach(([id, r]) => { if (["mafia", "godfather"].includes(r)) S.mafiaIds.add(id); });
        S.banner = `WINNER: ${p.winner.toUpperCase()}`;
        log({ cls: "win", html: `🏆 ${p.winner.toUpperCase()} win` });
        log({ cls: "sys", html: "Reveal: " + Object.keys(p.final_roles).map(id => `${p.names[id]}=${p.final_roles[id]}`).join(", ") });
        Panels.hideAction();
        break;
    }
  }

  // ---------------- render ----------------
  function render() {
    $("phase").textContent = (S.phase || "").replace(/_/g, " ") + (S.day ? " · day " + S.day : "");
    $("phase").className = (S.phase || "").startsWith("night") ? "night" : "";
    $("alivebadge").textContent = `${S.alive.size}/${S.players.length} alive`;
    Table.render(S);
  }

  let logEl;
  function log(o) {
    logEl = logEl || $("log");
    const div = document.createElement("div");
    div.className = "line " + (o.cls || "");
    div.innerHTML = (o.who ? `<span class="who">${esc(o.who)}:</span> ` : "") + (o.html || "");
    logEl.appendChild(div);
    logEl.scrollTop = logEl.scrollHeight;
  }
  function esc(s) { return (s == null ? "" : String(s)).replace(/[&<>]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c])); }
})();
