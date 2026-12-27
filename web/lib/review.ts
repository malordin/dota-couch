/** Splits the plain text review into the verdict, key fights, timed stages, mistake notes and the rule. */
export type Moment = { from: number; to: number; range: string; text: string };
export type MistakeNote = { t: number; time: string; text: string };

export function parseReview(text: string) {
  const parts = text.trim().split(/\n+/);
  const paragraphs: string[] = [];
  const fights: Moment[] = [];
  const moments: Moment[] = [];
  const mistakes: MistakeNote[] = [];
  let exercise = "";
  parts.forEach((part, i) => {
    const f = part.match(/^ФАЙТ\s+((\d{1,3}):([0-5]\d)\s*[\u2013\u2014-]\s*(\d{1,3}):([0-5]\d))[.: ]*\s*/);
    if (f) {
      fights.push({
        from: +f[2] * 60 + +f[3],
        to: +f[4] * 60 + +f[5],
        range: f[1],
        text: part.slice(f[0].length),
      });
      return;
    }
    const err = part.match(/^ОШИБКА\s+((\d{1,3}):([0-5]\d))[.: ]*\s*/);
    if (err) {
      mistakes.push({
        t: +err[2] * 60 + +err[3],
        time: err[1],
        text: part.slice(err[0].length),
      });
      return;
    }
    const m = part.match(/^((\d{1,3}):([0-5]\d)\s*[\u2013\u2014-]\s*(\d{1,3}):([0-5]\d))[.: ]*\s*/);
    if (m)
      moments.push({
        from: +m[2] * 60 + +m[3],
        to: +m[4] * 60 + +m[5],
        range: m[1],
        text: part.slice(m[0].length),
      });
    else if ((moments.length || fights.length || mistakes.length) && i === parts.length - 1) exercise = part;
    else paragraphs.push(part);
  });
  return { paragraphs, fights, moments, mistakes, exercise };
}
