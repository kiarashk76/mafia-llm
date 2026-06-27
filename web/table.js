/* Round-table SVG renderer. Table.init(svg, onSeatClick); Table.render(state). */
(function () {
  const NS = "http://www.w3.org/2000/svg";
  const CX = 300, CY = 300, R = 215, SEAT_R = 30;
  let svg = null, onSeat = () => {};

  function el(tag, attrs, text) {
    const n = document.createElementNS(NS, tag);
    for (const k in attrs) n.setAttribute(k, attrs[k]);
    if (text != null) n.textContent = text;
    return n;
  }
  function pos(i, n) {
    const a = -Math.PI / 2 + (i * 2 * Math.PI) / n;
    return { x: CX + R * Math.cos(a), y: CY + R * Math.sin(a) };
  }
  function wrap(text, per, max) {
    const words = (text || "").split(/\s+/); const lines = []; let cur = "";
    for (const w of words) {
      if ((cur + " " + w).trim().length > per) { lines.push(cur.trim()); cur = w; }
      else cur += " " + w;
      if (lines.length >= max) break;
    }
    if (cur && lines.length < max) lines.push(cur.trim());
    if (lines.length === max) lines[max - 1] += "…";
    return lines;
  }

  function init(svgEl, onSeatClick) { svg = svgEl; onSeat = onSeatClick || (() => {}); }

  function render(s) {
    if (!svg) return;
    svg.setAttribute("viewBox", "0 0 600 600");
    svg.innerHTML = "";
    const n = s.players.length || 1;

    // center: day / phase
    const night = s.phase && s.phase.startsWith("night") || s.phase === "night";
    svg.appendChild(el("circle", { cx: CX, cy: CY, r: 120, fill: night ? "#141226" : "#141a2a", stroke: "var(--line)" }));
    svg.appendChild(el("text", { x: CX, y: CY - 70, "text-anchor": "middle", "font-size": 30 }, night ? "🌙" : "☀️"));
    svg.appendChild(el("text", { x: CX, y: CY - 36, "text-anchor": "middle", fill: "var(--muted)", "font-size": 14 },
      (night ? "NIGHT " : "DAY ") + (s.day || 1)));

    // current speaker bubble
    if (s.currentSpeaker && s.speakerText) {
      const nm = name(s, s.currentSpeaker);
      const lines = wrap(nm + ": " + s.speakerText, 30, 4);
      lines.forEach((ln, i) =>
        svg.appendChild(el("text", { x: CX, y: CY - 6 + i * 18, "text-anchor": "middle", fill: "var(--txt)", "font-size": 13 }, ln)));
    } else if (s.banner) {
      svg.appendChild(el("text", { x: CX, y: CY + 6, "text-anchor": "middle", fill: "var(--muted)", "font-size": 13 }, s.banner));
    }
    // dawn counts
    svg.appendChild(el("text", { x: CX, y: CY + 92, "text-anchor": "middle", fill: "var(--muted)", "font-size": 12 },
      `out — mafia ${s.mafiaOut || 0} · citizens ${s.citizenOut || 0}`));

    // night-action overlay (God view): show the detective check, doctor save, mafia kill
    if (night && s.isGod && s.night) {
      const seatOf = role => { const p = s.players.find(x => s.roles[x.id] === role); return p ? p.id : null; };
      const drawAction = (fromId, toId, color, label) => {
        const fi = seatIndex(s, fromId), ti = seatIndex(s, toId);
        if (fi < 0 || ti < 0) return;
        const a = pos(fi, n), b = pos(ti, n);
        svg.appendChild(el("line", { x1: a.x, y1: a.y, x2: b.x, y2: b.y, stroke: color, "stroke-width": 2.5, "stroke-dasharray": "2 5", "stroke-linecap": "round" }));
        const mx = (a.x + b.x) / 2, my = (a.y + b.y) / 2;
        svg.appendChild(el("text", { x: mx, y: my - 4, "text-anchor": "middle", fill: color, "font-size": 12 }, label));
      };
      const det = s.night.detective, doc = s.night.doctor, kill = s.night.mafiaKill;
      if (det && det.target) drawAction(seatOf("detective"), det.target, "var(--accent)",
        "🔎 " + (det.result === undefined ? "?" : (det.result ? "MAFIA" : "clean")));
      if (doc && doc.target) drawAction(seatOf("doctor"), doc.target, "var(--citizen)", "⛑ save");
      if (kill && kill.target) drawAction(s.headMafia || seatOf("godfather"), kill.target, "var(--mafia)", "🔪 kill");
    }

    // challenge arrow
    if (s.challenge) {
      const ci = seatIndex(s, s.challenge.challenger), si = seatIndex(s, s.challenge.speaker);
      if (ci >= 0 && si >= 0) {
        const a = pos(ci, n), b = pos(si, n);
        svg.appendChild(el("line", { x1: a.x, y1: a.y, x2: b.x, y2: b.y, stroke: "#7fd1e0", "stroke-width": 2, "stroke-dasharray": "5 4" }));
      }
    }

    // seats
    s.players.forEach((p, idx) => {
      const i = p.seat != null ? p.seat : idx;
      const { x, y } = pos(i, n);
      const alive = s.alive.has(p.id);
      const g = el("g", { transform: `translate(${x},${y})`, style: "cursor:pointer" });
      g.addEventListener("click", () => onSeat(p.id));

      const isMafia = s.mafiaIds && s.mafiaIds.has(p.id);
      let stroke = "var(--line)", sw = 2;
      if (p.id === s.currentSpeaker) { stroke = "var(--accent)"; sw = 4; }
      else if (s.isGod && isMafia) { stroke = "var(--mafia)"; sw = 3; }
      if (p.id === s.selected) { stroke = "var(--gold)"; sw = 4; }

      g.appendChild(el("circle", { r: SEAT_R, fill: alive ? "var(--panel2)" : "#10131b",
        stroke, "stroke-width": sw, opacity: alive ? 1 : 0.45 }));
      // role/initial
      const label = s.isGod && s.roles[p.id] ? roleGlyph(s.roles[p.id]) : (alive ? "🙂" : "☠");
      g.appendChild(el("text", { y: 6, "text-anchor": "middle", "font-size": 22 }, alive ? label : "☠"));
      // name
      g.appendChild(el("text", { y: SEAT_R + 16, "text-anchor": "middle", fill: "var(--txt)", "font-size": 13,
        "font-weight": p.id === s.currentSpeaker ? 700 : 400 }, p.name));
      // controller + role text (god)
      const sub = (s.isGod && s.roles[p.id]) ? s.roles[p.id] : (p.controller === "human" ? "human" : (p.controller === "llm" ? "AI" : ""));
      if (sub) g.appendChild(el("text", { y: SEAT_R + 31, "text-anchor": "middle", fill: "var(--muted)", "font-size": 11 }, sub));
      // head mafia crown (god)
      if (s.isGod && p.id === s.headMafia) g.appendChild(el("text", { x: 0, y: -SEAT_R - 6, "text-anchor": "middle", "font-size": 16 }, "👑"));
      // strikes
      if (s.strikes && s.strikes[p.id]) g.appendChild(el("text", { x: SEAT_R - 4, y: -SEAT_R + 6, "font-size": 14 }, "⚠".repeat(s.strikes[p.id])));
      // reactions to current speech
      const rc = s.reactions && s.reactions[p.id];
      if (rc && (rc.up || rc.down)) {
        const t = (rc.up ? "👍" + rc.up : "") + (rc.down ? " 👎" + rc.down : "");
        g.appendChild(el("text", { x: -SEAT_R - 4, y: 0, "text-anchor": "end", "font-size": 13 }, t.trim()));
      }
      svg.appendChild(g);
    });
  }

  function name(s, id) { const p = s.players.find(p => p.id === id); return p ? p.name : id; }
  function seatIndex(s, id) { const p = s.players.find(p => p.id === id); return p ? (p.seat != null ? p.seat : -1) : -1; }
  function roleGlyph(role) {
    return ({ godfather: "🎩", mafia: "🔪", detective: "🔎", doctor: "⛑", citizen: "🙂" })[role] || "🙂";
  }

  window.Table = { init, render };
})();
