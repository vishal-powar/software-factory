import { useEffect, useState } from "react";
import { api } from "./api";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";

type Health = { status: string };

export default function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<Health>("/health").then(setHealth).catch(e => setError(e instanceof Error ? e.message : String(e)));
  }, []);

  return (
    <div className="min-h-screen bg-background text-foreground">
      <header className="border-b bg-card px-6 py-3 font-semibold">{"{{app_name}}"}</header>
      <main className="mx-auto flex max-w-6xl flex-col gap-6 px-4 py-6">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">{"{{app_name}}"}</h1>
          <p className="text-muted-foreground">Welcome</p>
        </div>
        <Card>
          <CardHeader><CardTitle>Status</CardTitle></CardHeader>
          <CardContent>
            {error ? <Alert variant="destructive" role="alert"><AlertDescription>Backend not reachable: {error}</AlertDescription></Alert>
              : !health ? <div role="status" className="flex items-center gap-2 text-muted-foreground"><Skeleton className="h-4 w-4 rounded-full" />Checking the backend…</div>
              : <p>Backend <Badge>{health.status}</Badge></p>}
          </CardContent>
        </Card>
      </main>
    </div>
  );
}
