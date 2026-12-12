import { buildApp } from './app.js'
import { createPool } from './db.js'
import { pgStore } from './store.js'

const app = buildApp(pgStore(createPool()))
const port = Number(process.env.PORT ?? 3000)

app.listen({ port, host: '0.0.0.0' }).then(() => console.log(`api listening on http://localhost:${port}`))
