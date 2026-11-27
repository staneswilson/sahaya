"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/$/, "");

type DistrictAlert = {
  district: string;
  level: string;
  hazard?: string | null;
  validFor?: string | null;
  issuedAt?: string | null;
  sourceUrl: string;
  fetchedAt?: string | null;
  stale: boolean;
};

type QuestionStat = {
  question: string;
  lang: string;
  count: number;
};

type FeedStatus = {
  alertsAvailable: boolean;
  alertsFetchedAt?: string | null;
  alertsStale: boolean;
  riverLevelsAvailable: boolean;
  riverLevelsFetchedAt?: string | null;
  riverLevelsStale: boolean;
  reliefCampsAvailable: boolean;
  reliefCampsFetchedAt?: string | null;
  reliefCampsStale: boolean;
  totalQueries: number;
  totalRefusals: number;
};

type DashboardData = {
  alertsByDistrict: DistrictAlert[];
  topQuestions: QuestionStat[];
  refusedQuestions: QuestionStat[];
  feedStatus: FeedStatus;
};

const DASHBOARD_QUERY = `
  query VolunteerDashboard {
    alertsByDistrict {
      district
      level
      hazard
      validFor
      issuedAt
      sourceUrl
      fetchedAt
      stale
    }
    topQuestions(limit: 10, days: 7) {
      question
      lang
      count
    }
    refusedQuestions(limit: 15, days: 7) {
      question
      lang
      count
    }
    feedStatus {
      alertsAvailable
      alertsFetchedAt
      alertsStale
      riverLevelsAvailable
      riverLevelsFetchedAt
      riverLevelsStale
      reliefCampsAvailable
      reliefCampsFetchedAt
      reliefCampsStale
      totalQueries
      totalRefusals
    }
  }
`;

export default function DashboardPage() {
  const [data, setData] = useState<DashboardData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(`${API_URL}/graphql`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query: DASHBOARD_QUERY }),
      });
      if (!res.ok) throw new Error(`GraphQL responded ${res.status}`);
      const json = await res.json();
      if (json.errors?.length) {
        throw new Error(json.errors[0].message ?? "GraphQL query error");
      }
      setData(json.data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load dashboard.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <main>
      <header className="dash-header">
        <div>
          <h1>Volunteer Dashboard</h1>
          <p className="tagline">
            Live district alerts, frequent queries, and refused questions (corpus gaps).
          </p>
        </div>
        <div className="dash-actions">
          <Link href="/" className="nav-link">
            ← Ask Sahaya
          </Link>
          <button type="button" className="example" onClick={() => void load()} disabled={loading}>
            {loading ? "Refreshing…" : "Refresh"}
          </button>
        </div>
      </header>

      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}

      {data && (
        <>
          <section className="panel">
            <div className="panel-head">
              <h2>Feed &amp; Query Status</h2>
              <span className="meta">
                {data.feedStatus.totalQueries} queries · {data.feedStatus.totalRefusals} refusals
              </span>
            </div>
            <p className="meta">
              Alerts:{" "}
              {data.feedStatus.alertsAvailable
                ? `fetched ${data.feedStatus.alertsFetchedAt ?? "unknown"}${
                    data.feedStatus.alertsStale ? " (STALE >6h)" : ""
                  }`
                : "unavailable"}
              {" · "}
              Rivers:{" "}
              {data.feedStatus.riverLevelsAvailable
                ? `fetched ${data.feedStatus.riverLevelsFetchedAt ?? "unknown"}${
                    data.feedStatus.riverLevelsStale ? " (STALE >6h)" : ""
                  }`
                : "unavailable"}
              {" · "}
              Camps:{" "}
              {data.feedStatus.reliefCampsAvailable
                ? `fetched ${data.feedStatus.reliefCampsFetchedAt ?? "unknown"}${
                    data.feedStatus.reliefCampsStale ? " (STALE >6h)" : ""
                  }`
                : "unavailable"}
            </p>
          </section>

          <section className="panel">
            <h2>Current Alerts by District</h2>
            {data.alertsByDistrict.length === 0 ? (
              <p className="meta">No active district alerts in the cached feed.</p>
            ) : (
              <ul className="alert-list">
                {data.alertsByDistrict.map((a, idx) => (
                  <li key={`${a.district}-${idx}`} className="alert-item">
                    <span className={`badge badge-${a.level}`}>{a.level.toUpperCase()}</span>
                    <strong>{a.district}</strong>
                    {a.hazard && <span> — {a.hazard}</span>}
                    {a.stale && <span className="stale-tag">STALE (&gt;6h)</span>}
                    <span className="meta">
                      <a href={a.sourceUrl} target="_blank" rel="noopener noreferrer">
                        Official source
                      </a>
                      {a.issuedAt ? ` · issued ${a.issuedAt}` : ""}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className="panel">
            <h2>Most Asked Questions (7d)</h2>
            {data.topQuestions.length === 0 ? (
              <p className="meta">No logged questions yet.</p>
            ) : (
              <ol className="stat-list">
                {data.topQuestions.map((q, i) => (
                  <li key={i}>
                    <span>{q.question}</span>{" "}
                    <span className="meta">
                      [{q.lang}] · {q.count}×
                    </span>
                  </li>
                ))}
              </ol>
            )}
          </section>

          <section className="panel">
            <h2>Refused Questions (Content Gaps)</h2>
            {data.refusedQuestions.length === 0 ? (
              <p className="meta">No refusals logged in the last 7 days.</p>
            ) : (
              <ol className="stat-list">
                {data.refusedQuestions.map((q, i) => (
                  <li key={i}>
                    <span>{q.question}</span>{" "}
                    <span className="meta">
                      [{q.lang}] · {q.count}×
                    </span>
                  </li>
                ))}
              </ol>
            )}
          </section>
        </>
      )}
    </main>
  );
}
