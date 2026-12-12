import pg from 'pg'

export function databaseUrl(): string {
  return process.env.DATABASE_URL ?? 'postgres://app:app@localhost:5433/tasks'
}

export function createPool(): pg.Pool {
  return new pg.Pool({ connectionString: databaseUrl() })
}
