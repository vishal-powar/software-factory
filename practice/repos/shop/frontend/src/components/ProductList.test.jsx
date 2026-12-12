import { describe, it, expect, afterEach } from 'vitest';
import { render, screen, cleanup } from '@testing-library/react';
import ProductList from './ProductList';

afterEach(cleanup);

describe('ProductList', () => {
  it('shows one row per product with a formatted price', () => {
    render(<ProductList products={[{ id: 1, name: 'Notebook', price: 120, stock: 25 }]} />);
    expect(screen.getByText('Notebook')).toBeTruthy();
    expect(screen.getByText('₹120.00')).toBeTruthy();
  });

  it('shows an empty state', () => {
    render(<ProductList products={[]} />);
    expect(screen.getByText('No products yet.')).toBeTruthy();
  });
});
