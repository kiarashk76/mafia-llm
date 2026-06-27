/* Side notebook panel + human action widget. */
(function () {
  function esc(s) { return (s == null ? "" : String(s)).replace(/[&<>]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c])); }

  function renderSide(state) {
    const side = document.getElementById("side");
    const id = state.selected;
    if (!id) { side.innerHTML = `<div class="sechead">Player</div><p style="color:var(--muted)">Click a seat to inspect it.</p>`; return; }
    const p = state.players.find(x => x.id === id);
    if (!p) { side.innerHTML = ""; return; }
    const canSee = state.isGod || id === state.myView;
    let html = `<div class="sechead">Player</div><div style="font-size:18px;font-weight:700">${esc(p.name)}</div>`;
    const bits = [];
    if (!state.alive.has(id)) bits.push("☠ out");
    if (state.isGod && state.roles[id]) bits.push(esc(state.roles[id]) + (id === state.headMafia ? " 👑" : ""));
    bits.push(p.controller === "llm" ? "AI" : p.controller);
    if (state.strikes[id]) bits.push("⚠".repeat(state.strikes[id]) + " strike");
    html += `<div style="color:var(--muted);font-size:13px;margin:2px 0 4px">${bits.join(" · ")}</div>`;

    const b = state.beliefs[id];
    if (!canSee) {
      html += `<p style="color:var(--muted)">Beliefs are hidden — only the God view (or this player) can see a notebook.</p>`;
    } else if (!b) {
      html += `<p style="color:var(--muted)">No notebook yet (this player hasn't acted).</p>`;
    } else {
      if (b.plan) html += `<div class="sechead">Plan</div><div class="plan">${esc(b.plan)}</div>`;
      if (b.public_story) html += `<div class="sechead">Public story</div><div class="plan">${esc(b.public_story)}</div>`;
      const reads = b.reads || {};
      const keys = Object.keys(reads).sort((a, c) => (reads[c].suspicion || 0) - (reads[a].suspicion || 0));
      if (keys.length) {
        html += `<div class="sechead">Reads (suspicion)</div>`;
        for (const k of keys) {
          const r = reads[k];
          html += `<div class="read"><div>${esc(k)} <span class="tag ${esc(r.guess)}">${esc(r.guess)}</span>
            <div class="bar"><i style="width:${Math.max(0, Math.min(100, r.suspicion || 0))}%"></i></div>
            <div style="color:var(--muted);font-size:12px">${esc(r.note || "")}</div></div>
            <div style="color:var(--muted)">${r.suspicion || 0}</div></div>`;
        }
      }
      if (b.facts && b.facts.length) {
        html += `<div class="sechead">Derived facts</div>`;
        for (const f of b.facts) html += `<div class="fact ${factClass(f)}">${esc(f)}</div>`;
      }
    }
    side.innerHTML = html;
  }
  function factClass(f) {
    if (/objective/.test(f)) return "obj"; if (/pattern/.test(f)) return "pat";
    if (/interpretive/.test(f)) return "interp"; return "";
  }

  // ---- human action widget ----
  let timer = null;
  function showAction(req, nameOf, onSubmit) {
    const box = document.getElementById("action");
    const d = req.decision, ctx = req.context || {}, cand = (req.view && req.view.candidates) || [];
    let body = "", footer = `<button class="primary" id="act-send">Send</button>`;
    const opts = (ids, type) => ids.map(i =>
      `<label><input type="${type}" name="opt" value="${i}"> ${esc(nameOf(i))}</label>`).join("");

    if (d === "speak") body = `<textarea id="act-text" placeholder="Speak (max ~${ctx.word_cap || 110} words). Do NOT claim a role."></textarea>`;
    else if (d === "want_challenge") { body = `<div>Challenge ${esc(nameOf(ctx.speaker))}?</div>`;
      footer = `<button class="primary" data-want="1">Yes</button> <button data-want="0">No</button>`; }
    else if (d === "choose_challenger") body = `<div>Pick at most one challenger:</div><div class="opts">${opts(ctx.requesters || [], "radio")}<label><input type="radio" name="opt" value=""> none</label></div>`;
    else if (d === "react") footer = `<button data-react="up">👍</button> <button data-react="down">👎</button> <button data-react="none">none</button>`;
    else if (d === "accusation_vote" || d === "final_vote") body = `<div>Vote (you may pick several or none):</div><div class="opts">${opts(cand, "checkbox")}</div>`;
    else if (d === "mafia_deliberate") body = `<textarea id="act-text" placeholder="message to your mafia"></textarea><div class="opts">${opts(cand, "radio")}</div>`;
    else if (d === "head_mafia_decide" || d === "detective_query" || d === "doctor_save") body = `<div class="opts">${opts(cand, "radio")}</div>`;

    box.innerHTML = `<div class="ahead"><b>${labelFor(d)}</b><span class="timer" id="act-timer"></span></div>
      ${body}<div class="opts">${footer}</div>`;
    box.classList.remove("hidden");

    const chosen = () => Array.from(box.querySelectorAll('input[name=opt]:checked')).map(x => x.value).filter(Boolean);
    box.querySelectorAll("[data-want]").forEach(btn => btn.onclick = () => finish({ want: btn.dataset.want === "1" }));
    box.querySelectorAll("[data-react]").forEach(btn => btn.onclick = () => finish({ reaction: btn.dataset.react }));
    const send = box.querySelector("#act-send");
    if (send) send.onclick = () => {
      if (d === "speak") finish({ speech: val("act-text"), confidence: 50 });
      else if (d === "choose_challenger") finish({ choice: (chosen()[0] || null) });
      else if (d === "accusation_vote" || d === "final_vote") finish({ votes: chosen() });
      else if (d === "mafia_deliberate") finish({ to_team: val("act-text"), proposed_target: chosen()[0] || null });
      else if (d === "head_mafia_decide") finish({ final_target: chosen()[0] || null });
      else if (d === "detective_query" || d === "doctor_save") finish({ target: chosen()[0] || null });
      else finish({});
    };

    let left = Math.round(req.deadline_s || 45);
    const tEl = box.querySelector("#act-timer");
    clearInterval(timer);
    timer = setInterval(() => { tEl.textContent = left + "s"; if (--left < 0) { finish(null); } }, 1000);
    tEl.textContent = left + "s";

    function finish(payload) { clearInterval(timer); box.classList.add("hidden"); onSubmit(payload); }
    function val(id) { const e = document.getElementById(id); return e ? e.value : ""; }
  }
  function hideAction() { clearInterval(timer); document.getElementById("action").classList.add("hidden"); }
  function labelFor(d) {
    return ({ speak: "Your turn — speak", want_challenge: "Challenge?", choose_challenger: "Choose challenger",
      react: "React", accusation_vote: "Accusation vote", final_vote: "Final vote",
      mafia_deliberate: "Mafia: propose a kill", head_mafia_decide: "Head mafia: final call",
      detective_query: "Investigate", doctor_save: "Protect someone" }[d]) || d;
  }

  window.Panels = { renderSide, showAction, hideAction };
})();
