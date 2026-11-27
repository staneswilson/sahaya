"use client";

import Link from "next/link";
import { FormEvent, ReactNode, useEffect, useState } from "react";

const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/$/, "");
const TOKEN_KEY = "sahaya_user_token";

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

type AgentStep = {
  agent: string;
  duration_ms: number;
  status: string;
  output_summary: Record<string, unknown>;
};

type AskResponse = {
  lang: "en" | "ml";
  answer: string;
  refused: boolean;
  citations: Citation[];
  disclaimer: string;
  tools_used: string[];
  timings_ms: Record<string, number>;
  consent_prompt?: string | null;
  memory_deleted?: boolean;
  trace?: AgentStep[] | null;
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
  const [userToken, setUserToken] = useState<string | null>(null);
  const [showTrace, setShowTrace] = useState(false);

  useEffect(() => {
    const saved = window.localStorage.getItem(TOKEN_KEY);
    if (saved) {
      setUserToken(saved);
      return;
    }
    fetch(`${API_URL}/session`, { method: "POST" })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (d?.user_token) {
          window.localStorage.setItem(TOKEN_KEY, d.user_token);
          setUserToken(d.user_token);
        }
      })
      .catch(() => {});
  }, []);

  async function ask(e: FormEvent) {
    e.preventDefault();
    if (question.trim().length < 2) return;
    setLoading(true);
    setError(null);
    setResult(null);
    try {
      const headers: Record<string, string> = { "Content-Type": "application/json" };
      if (userToken) headers["X-Sahaya-User-Token"] = userToken;
      const res = await fetch(`${API_URL}/ask`, {
        method: "POST",
        headers,
        body: JSON.stringify({ question, include_trace: showTrace }),
      });
      if (!res.ok) throw new Error(`The service answered ${res.status}. Please try again.`);
      setResult(await res.json());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong.");
    } finally {
      setLoading(false);
    }
  }

  async function respondConsent(consented: boolean) {
    if (!userToken) return;
    await fetch(`${API_URL}/memory/consent`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Sahaya-User-Token": userToken,
      },
      body: JSON.stringify({ consented }),
    });
    setResult((prev) => (prev ? { ...prev, consent_prompt: null } : prev));
  }

  const cited = new Set(result?.citations.map((c) => c.n) ?? []);

  return (
    <main>
      <header>
        <div className="dash-header">
          <h1>Sahaya</h1>
          <Link href="/dashboard" className="nav-link">
            Volunteer Dashboard →
          </Link>
        </div>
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
          placeholder="e.g. What should I do before a flood? (type /forget to erase remembered preferences)"
        />
        <div className="row">
          <button type="submit" disabled={loading || question.trim().length < 2}>
            {loading ? "Checking sources…" : "Ask"}
          </button>
          <label className="trace-toggle">
            <input
              type="checkbox"
              checked={showTrace}
              onChange={(e) => setShowTrace(e.target.checked)}
            />
            Show agent trace
          </label>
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
          {result.consent_prompt && (
            <div className="consent-box">
              <span>{result.consent_prompt}</span>
              <div className="consent-buttons">
                <button type="button" className="example" onClick={() => void respondConsent(true)}>
                  Yes, remember
                </button>
                <button type="button" className="example" onClick={() => void respondConsent(false)}>
                  No thanks
                </button>
              </div>
            </div>
          )}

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

          {result.trace && result.trace.length > 0 && (
            <details className="trace-panel" open>
              <summary>Agent execution trace</summary>
              <ul>
                {result.trace.map((step, i) => (
                  <li key={i}>
                    <strong>{step.agent}</strong> ({step.status}, {step.duration_ms} ms) —{" "}
                    <code>{JSON.stringify(step.output_summary)}</code>
                  </li>
                ))}
              </ul>
            </details>
          )}

          <p className="disclaimer">{result.disclaimer}</p>
        </section>
      )}
    </main>
  );
}
