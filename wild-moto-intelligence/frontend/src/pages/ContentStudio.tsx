import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api, type AiUsage } from "../api";
import { Callout, Card, DisabledNote, Loading, PageHead } from "../components";
import { fmtMoney } from "../format";

export default function ContentStudio() {
  const { data, isLoading } = useQuery({ queryKey: ["ai-usage"], queryFn: () => api.get<AiUsage>("/ai/usage") });
  return (
    <>
      <PageHead title="Content Studio" lede="AI-assisted drafting of news articles, model descriptions, SEO titles, meta descriptions, alt text and CMS-ready HTML — grounded in the official sources already collected." />
      <div className="stack">
        <Callout tone="info">
          <strong>Content generation is planned for Phase 5 and is not implemented in this version.</strong> Nothing on this page
          calls an AI service. Monitoring, change detection and exports work fully without AI.
        </Callout>
        <div className="grid grid-2">
          <Card title="How it will work">
            <ol className="small ink-2" style={{ margin: 0, paddingLeft: 18, lineHeight: 1.7 }}>
              <li>Pick reviewed findings and the stored source versions that support them.</li>
              <li>Preview the exact source material and an estimated cost <em>before</em> anything is sent.</li>
              <li>Approve the single operation explicitly; it is refused if it would exceed the monthly budget.</li>
              <li>Edit the draft: every factual claim must cite a stored source; figures not in the sources are flagged.</li>
              <li>Export HTML or JSON for the Wild CMS Toolkit. Nothing is published to live dealer sites.</li>
            </ol>
          </Card>
          <Card title="AI status">
            {isLoading || !data ? <Loading /> : (
              <dl className="kv">
                <dt>AI features</dt><dd>{data.enabled ? "Enabled" : <DisabledNote>Disabled (default)</DisabledNote>}</dd>
                <dt>Provider / model</dt><dd>{data.provider} · <span className="mono">{data.model}</span></dd>
                <dt>Requests this month</dt><dd>{data.requests_this_month}</dd>
                <dt>Spend this month</dt><dd>{fmtMoney(data.month_spend_usd)} of {fmtMoney(data.monthly_budget_usd)} <span className="muted small">(estimate)</span></dd>
                <dt>API key stored</dt><dd>{data.keys_configured[data.provider] ? "Yes (OS credential store)" : "No"}</dd>
              </dl>
            )}
            <div style={{ marginTop: 12 }}><Link className="btn sm" to="/settings">AI settings</Link></div>
          </Card>
        </div>
        <Card title="Available now without AI">
          <ul className="small ink-2" style={{ margin: 0, paddingLeft: 18, lineHeight: 1.7 }}>
            <li><Link to="/specs">Technical Specifications</Link> — copy or download validated, semantic HTML/JSON specification tables.</li>
            <li><Link to="/intelligence">New Model Intelligence</Link> — export findings reports (HTML, CSV, JSON) with source links.</li>
            <li><Link to="/sources">Source Library</Link> — download the raw evidence stored for each source version.</li>
          </ul>
        </Card>
      </div>
    </>
  );
}
