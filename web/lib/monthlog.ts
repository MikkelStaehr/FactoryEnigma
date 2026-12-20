/** The month log (Danish markdown, written by the agents) split into its sections. */

export interface LogSection {
  heading: string;
  slug: string;
  body: string;
}

export interface MonthLog {
  title: string;
  intro: string; // the lines under the title (run, mode, cost)
  sections: LogSection[];
}

export function slugify(text: string): string {
  return text
    .toLowerCase()
    .normalize("NFKD")
    .replace(/[̀-ͯ]/g, "")
    .replace(/æ/g, "ae")
    .replace(/ø/g, "oe")
    .replace(/å/g, "aa")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "");
}

export function parseMonthLog(md: string): MonthLog {
  const lines = md.split("\n");
  let title = "";
  const intro: string[] = [];
  const sections: LogSection[] = [];
  let current: LogSection | null = null;
  const body: string[] = [];
  const flush = () => {
    if (current) {
      current.body = body.join("\n").trim();
      sections.push(current);
    }
    body.length = 0;
  };
  for (const line of lines) {
    if (line.startsWith("# ") && !title) {
      title = line.slice(2).trim();
    } else if (line.startsWith("## ")) {
      flush();
      const heading = line.slice(3).trim();
      current = { heading, slug: slugify(heading), body: "" };
    } else if (current) {
      body.push(line);
    } else {
      intro.push(line);
    }
  }
  flush();
  return { title, intro: intro.join("\n").trim(), sections };
}

export function section(log: MonthLog, heading: string): LogSection | undefined {
  return log.sections.find((s) => s.heading.toLowerCase() === heading.toLowerCase());
}
