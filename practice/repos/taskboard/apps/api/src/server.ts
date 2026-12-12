import { buildApp } from './app.js';
import { env } from './env.js';

buildApp().listen({ port: env.port, host: '127.0.0.1' }).then((url) => console.log(`api on ${url}`));
