const BASE = import.meta.env.VITE_API_URL || 'http://localhost:3000';

export async function fetchProducts() {
  const res = await fetch(`${BASE}/products`);
  if (!res.ok) throw new Error(`API error ${res.status}`);
  return res.json();
}
