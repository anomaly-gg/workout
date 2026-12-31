/* The stretch routine for the chosen equipment, as a flat list of timed steps. No DOM. */
function stretchSteps(equip = settings.equipment) {
  return STRETCHES.map(options => options.find(o => has(equip, o.needs)))
    .flatMap(s => (s.sides ? ["Left side", "Right side"] : [""]).map(side => ({ name: s.name, cue: s.cue, secs: s.secs, side })));
}
const stretchMinutes = steps => Math.round(steps.reduce((s, x) => s + x.secs + STRETCH_LEAD_IN, 0) / 60);
