/** Splits a streamed reply into speakable sentences (mirrors aurix/voice/tts.py SentenceSplitter). */
const END = /(?<=[.!?।…])["')\]]*\s+|\n{2,}|\n(?=\s*[-•*\d])/g;

export function speakable(text: string): string {
  return text
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
    .replace(/https?:\/\/\S+/g, "")
    .replace(/[*_#`>|]+/g, "")
    .replace(/^\s*[-•]\s+/gm, "")
    .replace(/\s+/g, " ")
    .trim();
}

export class SentenceSplitter {
  private buf = "";
  private spoken = 0;
  cut = false;
  private maxChars: number;
  private minChars: number;
  constructor(maxChars = 700, minChars = 12) {
    this.maxChars = maxChars;
    this.minChars = minChars;
  }

  feed(piece: string): string[] {
    this.buf += piece;
    return this.take(false);
  }

  flush(): string[] {
    return this.take(true);
  }

  private take(final: boolean): string[] {
    const out: string[] = [];
    while (!this.cut) {
      let head = this.buf;
      const fence = this.buf.indexOf("```");
      if (fence !== -1) {
        const close = this.buf.indexOf("```", fence + 3);
        if (close === -1 && !final) head = this.buf.slice(0, fence);
        else {
          this.buf = this.buf.slice(0, fence) + " " + (close !== -1 ? this.buf.slice(close + 3) : "");
          continue;
        }
      }
      let end = -1;
      for (const m of head.matchAll(END)) {
        if (head.slice(0, m.index).trim().length >= this.minChars) {
          end = (m.index ?? 0) + m[0].length;
          break;
        }
      }
      let sentence: string;
      if (end === -1) {
        if (!final || !this.buf.trim()) break;
        sentence = this.buf;
        this.buf = "";
      } else {
        sentence = this.buf.slice(0, end);
        this.buf = this.buf.slice(end);
      }
      const text = speakable(sentence);
      if (!text) continue;
      if (this.spoken && this.spoken + text.length > this.maxChars) {
        this.cut = true;
        break;
      }
      this.spoken += text.length;
      out.push(text);
    }
    return out;
  }
}
