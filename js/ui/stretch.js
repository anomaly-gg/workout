/* Guided stretch: one stretch at a time with a countdown, moving on by itself. Opened from Home and the finish screen.
   run = { steps, i, phase: "ready"|"hold"|"done", end, left }   left (ms) is set only while paused */
let stretchRun = null, stretchTimer = null;

const stretchCardHtml = title => `
  <div class="st-card">
    <div class="st-card-txt"><b>${esc(title)}</b><span>${stretchMinutes(stretchSteps())} min, guided. Back, hips and sides.</span></div>
    <button class="btn volt" data-stretch>Stretch</button>
  </div>`;
const wireStretchCard = root => $$("[data-stretch]", root).forEach(b => b.onclick = openStretch);

function openStretch() {
  unlockAudio();
  stretchRun = { steps: stretchSteps(), i: 0 };
  showLayer("stretch", true);
  keepAwake(true);
  gotoStretch(0);
}

function closeStretch() {
  clearInterval(stretchTimer);
  stretchRun = null;
  if (!session) keepAwake(false);
  showLayer("stretch", false);
}

function gotoStretch(i) {
  const run = stretchRun;
  if (i >= run.steps.length) return finishStretch();
  run.i = Math.max(0, i);
  startStretchPhase("ready", STRETCH_LEAD_IN);
  renderStretch();
  $("#stretch").scrollTop = 0;
}

function startStretchPhase(phase, secs) {
  Object.assign(stretchRun, { phase, total: secs, end: Date.now() + secs * 1000, left: null, lastBeep: null });
  clearInterval(stretchTimer);
  stretchTimer = setInterval(stretchTick, 200);
}

function finishStretch() {
  clearInterval(stretchTimer);
  stretchRun.phase = "done";
  chime(); buzz([60, 50, 200]);
  $("#stretch").innerHTML = `
    <div class="r-wrap">
      <div class="display st-done">All loose.</div>
      <p class="st-cue">Any day is a good day for this one, rest days too.</p>
      <button class="btn-go" id="stClose">Done</button>
    </div>`;
  $("#stClose").onclick = closeStretch;
}

function renderStretch() {
  const { steps, i } = stretchRun, s = steps[i], next = steps[i + 1];
  const size = Math.round(Math.min(240, innerWidth * .6, innerHeight * .3));
  $("#stretch").innerHTML = `
    <div class="r-wrap st-wrap">
      <button class="icon-btn h-close" id="stClose" aria-label="Stop stretching">${ICON.close}</button>
      <div class="eyebrow r-eyebrow">Stretch ${i + 1} of ${steps.length}</div>
      <div class="r-ring">${ringSvg(1, size, 12, "var(--volt)", `<div class="display tnum r-time" id="stTime"></div><div class="eyebrow" id="stLbl"></div>`)}</div>
      <div class="st-now">
        <div class="display st-name">${esc(s.name)}</div>
        ${s.side ? `<div class="chip push">${esc(s.side)}</div>` : ""}
      </div>
      <p class="st-cue">${esc(s.cue)} Ease off if it hurts.</p>
      <div class="r-ctrls">
        <button class="btn" id="stPrev" ${i === 0 ? "disabled" : ""}>Back</button>
        <button class="btn" id="stPause"></button>
        <button class="btn" id="stSkip">Skip</button>
      </div>
      <button class="btn quiet" id="stHow">${PLAY_ICON} How to</button>
      <div class="muted st-next">${next ? `Next: ${esc(next.name)}${next.side ? `, ${esc(next.side.toLowerCase())}` : ""}` : "Last one"}</div>
    </div>`;
  $("#stClose").onclick = closeStretch;
  $("#stPrev").onclick = () => gotoStretch(stretchRun.i - 1);
  $("#stSkip").onclick = () => gotoStretch(stretchRun.i + 1);
  $("#stPause").onclick = () => pauseStretch(stretchRun.left === null);
  $("#stHow").onclick = () => { pauseStretch(true); openTutorial(s.name); };
  drawStretch();
}

function pauseStretch(on) {
  const run = stretchRun;
  if (on && run.left === null) run.left = Math.max(0, run.end - Date.now());
  if (!on && run.left !== null) { run.end = Date.now() + run.left; run.left = null; }
  drawStretch();
}

const stretchSecsLeft = () => Math.ceil((stretchRun.left ?? stretchRun.end - Date.now()) / 1000);

function stretchTick() {
  const run = stretchRun;
  if (run.left !== null) return;
  const left = stretchSecsLeft();
  if (left <= 0) {
    if (run.phase === "hold") return gotoStretch(run.i + 1);
    startStretchPhase("hold", run.steps[run.i].secs);
    chime(); buzz(80);
  } else if (left <= 3 && run.lastBeep !== left) { run.lastBeep = left; tick(); }
  drawStretch();
}

function drawStretch() {
  const run = stretchRun, left = Math.max(0, stretchSecsLeft()), paused = run.left !== null;
  $("#stTime").textContent = left;
  $("#stLbl").textContent = paused ? "paused" : run.phase === "ready" ? "get ready" : "breathe";
  $("#stPause").textContent = paused ? "Resume" : "Pause";
  setRing($("#stretch .ring"), run.phase === "ready" ? 1 : left / run.total);
}
