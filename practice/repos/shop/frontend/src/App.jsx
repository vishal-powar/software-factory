import { useEffect, useState } from 'react';
import { fetchProducts } from './api';
import ProductList from './components/ProductList';

export default function App() {
  const [products, setProducts] = useState([]);
  const [error, setError] = useState('');

  useEffect(() => {
    fetchProducts().then(setProducts).catch((e) => setError(e.message));
  }, []);

  return (
    <main>
      <h1>Shop</h1>
      {error ? <p role="alert">{error}</p> : <ProductList products={products} />}
    </main>
  );
}
