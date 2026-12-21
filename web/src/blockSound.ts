type Cue = "place" | "clear" | "combo" | "blocked";

const notes: Record<Cue, number[]> = {
  place: [392, 523.25],
  clear: [523.25, 659.25, 783.99],
  combo: [523.25, 659.25, 783.99, 1046.5],
  blocked: [185, 138.59],
};

export function playBlockSound(context: AudioContext, cue: Cue, volume: number, size = 1) {
  if (context.state !== "running" || volume <= 0) return;
  const start = context.currentTime;
  const level = Math.min(volume, 100) / 100 * .09;
  notes[cue].forEach((frequency, index) => {
    const time = start + index * (cue === "place" ? .032 : .058);
    const duration = cue === "clear" || cue === "combo" ? .22 : cue === "place" ? .085 + size * .012 : .11;
    const note = context.createOscillator();
    const gain = context.createGain();
    const pitch = cue === "place" ? 1 - (size - 1) * .1 : 1;
    note.type = cue === "place" && size < 3 && !index ? "triangle" : "sine";
    note.frequency.setValueAtTime(frequency * pitch, time);
    if (cue === "place" && !index) note.frequency.exponentialRampToValueAtTime(165 * pitch, time + .065);
    gain.gain.setValueAtTime(.0001, time);
    gain.gain.linearRampToValueAtTime(level * (cue === "blocked" ? .35 : 1), time + .012);
    gain.gain.exponentialRampToValueAtTime(.0001, time + duration);
    note.connect(gain).connect(context.destination);
    note.start(time);
    note.stop(time + duration);
  });
}
