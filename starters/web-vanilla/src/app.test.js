import { describe, it, expect } from 'vitest';
import { renderApp } from './app.js';

describe('App', () => {
  it('renders the page heading', () => {
    const root = renderApp(document.createElement('div'));
    expect(root.querySelector('h1')).toBeTruthy();
  });
});
