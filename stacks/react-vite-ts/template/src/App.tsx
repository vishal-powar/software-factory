import { useEffect, useState } from "react";
import { api } from "./api";
import { Alert, Badge, Card, Loading, Page, PageHeader, Section } from "./ui/ui";

type Health = { status: string };

export default function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<Health>("/health").then(setHealth).catch(e => setError(e instanceof Error ? e.message : String(e)));
  }, []);

  return (
    <div className="ui-app">
      <header className="ui-topbar"><span className="ui-brand">{"{{app_name}}"}</span></header>
      <Page>
        <PageHeader title="{{app_name}}" subtitle="Welcome" />
        <Section title="Status">
          <Card>
            {error ? <Alert tone="danger">Backend not reachable: {error}</Alert>
              : !health ? <Loading label="Checking the backend…" />
              : <p>Backend <Badge tone="success">{health.status}</Badge></p>}
          </Card>
        </Section>
      </Page>
    </div>
  );
}
