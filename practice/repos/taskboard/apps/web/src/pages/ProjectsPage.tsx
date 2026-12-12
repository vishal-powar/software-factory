import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router';
import { api } from '../api';

export default function ProjectsPage() {
  const { data, isLoading } = useQuery({ queryKey: ['projects'], queryFn: api.projects });
  if (isLoading) return <p>Loading…</p>;
  return (
    <main>
      <h1>Projects</h1>
      <ul>
        {(data ?? []).map((p) => (
          <li key={p.id}><Link to={`/projects/${p.id}`}>{p.name}</Link></li>
        ))}
      </ul>
    </main>
  );
}
