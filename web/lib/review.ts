/** Splits the plain text review into the verdict, the timed episodes and the advice. */
export type Moment = { from: number; to: number; range: string; text: string };

export function parseReview(text: string) {
  const parts = text.trim().split(/\n+/);
  const paragraphs: string[] = [];
  const moments: Moment[] = [];
  let exercise = "";
  parts.forEach((part, i) => {
    const m = part.match(/^((\d{1,3}):([0-5]\d)\s*[\u2013\u2014-]\s*(\d{1,3}):([0-5]\d))[.: ]*\s*/);
    if (m)
      moments.push({
        from: +m[2] * 60 + +m[3],
        to: +m[4] * 60 + +m[5],
        range: m[1],
        text: part.slice(m[0].length),
      });
    else if (moments.length && i === parts.length - 1) exercise = part;
    else paragraphs.push(part);
  });
  return { paragraphs, moments, exercise };
}
