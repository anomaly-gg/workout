/* The guided stretch, in order. Each line lists alternatives: the first one your equipment allows is used.
   sides: held once per side, `secs` each. Names have a form video in videos.js. */
const STRETCH_LEAD_IN = 5;   // seconds to get into position before each one
const STRETCHES = [
  [{ name: "Cat-Cow", secs: 40, cue: "On hands and knees, slowly round your back up, then let it sink. Move with your breath." }],
  [{ name: "Open Books", secs: 30, sides: true, cue: "Lie on your side, knees bent. Open your top arm across to the other side and follow it with your eyes." }],
  [{ name: "Kneeling Hip Flexor Stretch", secs: 30, sides: true, cue: "One knee down, other foot in front. Tuck your hips under, then ease forward until the front of your hip stretches." }],
  [{ name: "Child's Pose Side Reach", secs: 30, sides: true, cue: "Sit back on your heels, arms long, then walk both hands over to one side." }],
  [{ name: "Easy Hang", needs: "bar|rings", secs: 25, cue: "Hang with straight arms and let your body go long. Keep your toes on the floor if that's easier." },
   { name: "Standing Side Bend", secs: 15, sides: true, cue: "Feet hip-width, one arm overhead, lean slowly to the other side." }],
];
