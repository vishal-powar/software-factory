import { formatPrice } from '../format';

export default function ProductList({ products }) {
  if (!products.length) return <p>No products yet.</p>;
  return (
    <table>
      <thead>
        <tr><th>Name</th><th>Price</th><th>Stock</th></tr>
      </thead>
      <tbody>
        {products.map((p) => (
          <tr key={p.id}>
            <td>{p.name}</td>
            <td>{formatPrice(p.price)}</td>
            <td>{p.stock}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
