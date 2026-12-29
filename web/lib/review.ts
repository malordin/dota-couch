/** Splits the plain text review into the verdict, lessons, topics, key fights, timed stages and mistake notes. */
export type Moment = { from: number; to: number; range: string; text: string };
export type MistakeNote = { t: number; time: string; text: string };
export type Topic = { title: string; text: string };

const TOPICS: Record<string, string> = {
  ПИКИ: "Пики",
  ЛИНИЯ: "Линия",
  КАРТА: "Карта: что делать после линии",
  ЗАКУП: "Закуп и прокачка",
  ВАРДЫ: "Варды",
  САППОРТ: "Саппорт",
};

export function parseReview(text: string) {
  const parts = text.trim().split(/\n+/);
  const paragraphs: string[] = [];
  const fights: Moment[] = [];
  const moments: Moment[] = [];
  const mistakes: MistakeNote[] = [];
  const lessons: string[] = [];
  const topics: Topic[] = [];
  let exercise = "";
  parts.forEach((part, i) => {
    const l = part.match(/^УРОК[.:]\s*/);
    if (l) {
      lessons.push(part.slice(l[0].length));
      return;
    }
    const topic = part.match(/^(ПИКИ|ЛИНИЯ|КАРТА|ЗАКУП|ВАРДЫ|САППОРТ)[.:]\s*/);
    if (topic) {
      topics.push({ title: TOPICS[topic[1]], text: part.slice(topic[0].length) });
      return;
    }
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
  return { paragraphs, fights, moments, mistakes, lessons, topics, exercise };
}
