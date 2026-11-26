// xTactician dashboard: one EventSource per match, no build step. All text is set with
// textContent (never innerHTML) because answers come from a model.
const params = new URLSearchParams(location.search);
const MATCH = params.get("match") || "3754251";
const api = (p) => `/api/matches/${MATCH}${p}`;
const $ = (id) => document.getElementById(id);
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const fmt = (v, d = 3) => (v == null ? "–" : Number(v).toFixed(d));
const CH = { left: "left flank", left_half_space: "left half-space", centre: "centre", right_half_space: "right half-space", right: "right flank" };
const seenAlerts = new Set();

function renderTeams(snap) {
  const box = $("teams"); box.replaceChildren();
  for (const t of snap.teams) {
    const p = el("div", "panel");
    p.append(el("h2", null, `${t.name}${t.sent_off ? ` (${11 - t.sent_off} men)` : ""}`));
    const w15 = t.windows.w15 || {}, w05 = t.windows.w05 || {};
    const m = el("div", "metrics");
    m.append(el("span", "h", "last 15 / 5 match-min"), el("span", "h", "15"), el("span", "h", "5"));
    const rows = [["xT generated", "xt_gen_total", 3], ["xT conceded", "xt_conc_total", 3], ["PPDA", "ppda", 1],
      ["Pressures / min", "pressures_per_min", 1], ["Def. action height (proxy, m)", "def_height_m_proxy", 1]];
    for (const [label, k, d] of rows) m.append(el("span", null, label), el("span", null, fmt(w15[k], d)), el("span", null, fmt(w05[k], d)));
    p.append(m);
    const ch = el("div", "channels");
    ch.append(el("div", "h muted", "xT conceded by channel, last 15 match-minutes"));
    const vals = w15.xt_conc_by_channel || {};
    const max = Math.max(0.05, ...Object.values(vals).map((v) => v || 0));
    for (const [k, label] of Object.entries(CH)) {
      const row = el("div", "channel"); const track = el("div", "track"); const fill = el("div", "fill");
      fill.style.width = `${Math.max(0, (vals[k] || 0) / max) * 100}%`; track.append(fill);
      row.append(el("span", null, label), track, el("span", null, fmt(vals[k])));
      ch.append(row);
    }
    p.append(ch);
    if (t.subs_remaining != null) p.append(el("div", "muted", `substitutions remaining: ${t.subs_remaining}`));
    box.append(p);
  }
}

function answerBlock(ans, rec) {
  const d = el("div");
  const tags = el("div");
  tags.append(el("span", `tag ${ans.degraded ? "warn" : "ok"}`, ans.degraded ? "template fallback" : rec?.outcome || "verified"));
  if (ans.insufficient_evidence) tags.append(el("span", "tag warn", "insufficient evidence"));
  tags.append(el("span", "tag", `confidence ${ans.confidence}`), el("span", "tag", `as of ${ans.as_of_minute}'`), el("span", "tag", `${ans.citations.length} citations`));
  d.append(tags, el("p", null, ans.observation));
  if (ans.historical_precedent) d.append(el("p", null, `Precedent: ${ans.historical_precedent}`));
  if (ans.recommended_adjustment) d.append(el("p", null, `Consider: ${ans.recommended_adjustment}`));
  if (ans.recommended_substitution) { const s = ans.recommended_substitution; d.append(el("p", null, `Substitution (${s.team}): ${s.player_off} off, ${s.player_on} on`)); }
  return d;
}

function addAlert(p) {
  if (seenAlerts.has(p.alert.id)) return;
  if (!seenAlerts.size) $("alerts").replaceChildren();
  seenAlerts.add(p.alert.id);
  $("alert-count").textContent = seenAlerts.size;
  const a = p.alert, ev = a.evidence;
  const box = el("div", "alert");
  box.append(el("strong", null, `${Math.round(a.match_second / 60)}' · FLANK OVERLOAD RISK · ${CH[a.channel] || a.channel}`));
  box.append(el("div", "evidence", `xT conceded ${fmt(ev.value)} over match-minutes ${Math.round(ev.window_start / 60)}–${Math.round(ev.window_end / 60)} vs baseline ${fmt(ev.baseline_mean)} ± ${fmt(ev.baseline_sd)} (n=${ev.baseline_n_segments} segments, ${ev.baseline_n_matches} matches), z=${fmt(ev.z, 1)}`));
  box.append(answerBlock(p.answer, p.record));
  $("alerts").prepend(box);
}

function renderSnap(snap) {
  $("title").textContent = snap.title;
  $("subtitle").textContent = `Match ${snap.match_id} · ${snap.match_date} · period ${snap.period}`;
  $("clock").textContent = `${snap.minute}'`;
  const [h, a] = snap.teams;
  $("score").textContent = `${h.goals ?? "–"} : ${a.goals ?? "–"}`;
  $("sv").textContent = `state v${snap.state_version}`;
  renderTeams(snap);
  for (const p of snap.alerts || []) addAlert(p);
}

async function control(action, value) {
  await fetch(api("/control"), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action, value }) });
}
$("pause").onclick = () => control("pause");
$("resume").onclick = () => control("resume");
$("speed").onchange = (e) => control("speed", Number(e.target.value));
$("seek").onchange = (e) => control("seek", Number(e.target.value));

$("ask").onsubmit = async (e) => {
  e.preventDefault();
  const q = $("question").value.trim(); if (!q) return;
  const slot = el("div", "answer"); slot.append(el("strong", null, q), el("p", "muted", "Thinking…"));
  $("answers").prepend(slot);
  try {
    const r = await fetch(api("/ask"), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question: q }) });
    const body = await r.json();
    slot.replaceChildren(el("strong", null, q), r.ok ? answerBlock(body.answer, body.record) : el("p", "muted", body.detail || "Request failed"));
  } catch (err) { slot.replaceChildren(el("strong", null, q), el("p", "muted", String(err))); }
};

fetch(api("/snapshot")).then((r) => r.ok && r.json()).then((s) => s && renderSnap(s)).catch(() => {});
const es = new EventSource(api("/events"));
es.addEventListener("tick", (e) => renderSnap(JSON.parse(e.data)));
es.addEventListener("alert", (e) => addAlert(JSON.parse(e.data)));
