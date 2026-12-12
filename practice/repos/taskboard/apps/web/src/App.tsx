import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Navigate, Route, Routes } from 'react-router';
import { api } from './api';
import LoginPage from './pages/LoginPage';
import ProjectsPage from './pages/ProjectsPage';
import TasksPage from './pages/TasksPage';

export function AppRoutes() {
  const guard = (el: React.ReactElement) => (api.signedIn() ? el : <Navigate to="/login" replace />);
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/" element={guard(<ProjectsPage />)} />
      <Route path="/projects/:id" element={guard(<TasksPage />)} />
    </Routes>
  );
}

export default function App({ client = new QueryClient() }: { client?: QueryClient }) {
  return (
    <QueryClientProvider client={client}>
      <AppRoutes />
    </QueryClientProvider>
  );
}
