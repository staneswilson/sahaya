"use client";

import { FormEvent, ReactNode, useState } from "react";

const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/$/, "");

type Citation = {
  n: number;
  title: string;
  url: string;
  kind: "document" | "live";
  section?: string | null;
  publisher?: string | null;
  published_date?: string | null;
  retrieved_at?: string | null;
};

type AskResponse = {
  lang: "en" | "ml";
  answer: string;
  refused: boolean;
  citations: Citation[];
  disclaimer: string;
  tools_used: string[];
  timings_ms: Record<string, number>;
};

const EXAMPLES = [
  "What should I do if water enters my house?",
  "Is there a red alert in Thrissur today?",
  "വീട്ടിൽ വെള്ളം കയറിയാൽ എന്ത് ചെയ്യണം?",
];

/** Turn "[2]" markers into links that jump to the matching source below. */
function withCitationLinks(text: string, cited: Set<number>): ReactNode[] {
  return text.split(/(\[\d+\])/g).map((part, i) => {
    const match = part.match(/^\[(\d+)\]$/);
    if (match && cited.has(Number(match[1]))) {
      return (
        <a key={i} href={`#source-${match[1]}`} className="cite">
          {part}
        </a>
      );
    }
    return part;
  });
}

export default function Home() {
  const [question, setQuestion] = useState("");
  const [result, setResult] = useState<AskResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  async function ask(e: FormEvent) {
    e.preventDefault();
    if (question.trim().length < 2) return;
    setLoading(true);
    setError(null);
    setResult(null);
    try {
      const res = await fetch(`${API_URL}/ask`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question }),
      });
      if (!res.ok) throw new Error(`The service answered ${res.status}. Please try again.`);
      setResult(await res.json());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong.");
    } finally {
      setLoading(false);
    }
  }

  const cited = new Set(result?.citations.map((c) => c.n) ?? []);

  return (
    <main>
      <header>
        <h1>Sahaya</h1>
        <p className="tagline">
          Disaster guidance for Kerala from official sources, in Malayalam or English.
        </p>
        <p className="warning">
          Not an official warning system. In an emergency call <strong>112</strong>.
        </p>
      </header>

      <form onSubmit={ask}>
        <label htmlFor="question">Your question</label>
        <textarea
          id="question"
          rows={3}
          value={question}
          maxLength={1000}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="e.g. What should I do before a flood?"
        />
        <div className="row">
          <button type="submit" disabled={loading || question.trim().length < 2}>
            {loading ? "Checking sources…" : "Ask"}
          </button>
          <div className="examples">
            {EXAMPLES.map((ex) => (
              <button type="button" key={ex} className="example" onClick={() => setQuestion(ex)}>
                {ex}
              </button>
            ))}
          </div>
        </div>
      </form>

      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}

      {result && (
        <section className="answer" lang={result.lang} aria-live="polite">
          <div className={result.refused ? "body refused" : "body"}>
            {result.answer.split("\n").map((line, i) => (
              <p key={i}>{withCitationLinks(line, cited)}</p>
            ))}
          </div>

          {result.citations.length > 0 && (
            <ol className="sources">
              {result.citations.map((c) => (
                <li key={c.n} id={`source-${c.n}`} value={c.n}>
                  {c.url ? (
                    <a href={c.url} target="_blank" rel="noopener noreferrer">
                      {c.title}
                    </a>
                  ) : (
                    c.title
                  )}
                  <span className="meta">
                    {[
                      c.kind === "live" ? "live data" : null,
                      c.publisher,
                      c.section,
                      c.published_date,
                      c.retrieved_at ? `fetched ${new Date(c.retrieved_at).toLocaleString()}` : null,
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </span>
                </li>
              ))}
            </ol>
          )}

          <p className="disclaimer">{result.disclaimer}</p>
        </section>
      )}
    </main>
  );
}
