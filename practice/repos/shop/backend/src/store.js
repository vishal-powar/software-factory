const seed = [
  { id: 1, name: 'Notebook', price: 120, stock: 25 },
  { id: 2, name: 'Gel pen', price: 30, stock: 0 },
  { id: 3, name: 'Desk lamp', price: 1450, stock: 4 },
  { id: 4, name: 'Water bottle', price: 399, stock: 12 },
];

let products = seed.map((p) => ({ ...p }));
let nextId = seed.length + 1;

const store = {
  all: () => products,
  get: (id) => products.find((p) => p.id === id),
  add(data) {
    const product = { id: nextId++, ...data };
    products.push(product);
    return product;
  },
  reset() {
    products = seed.map((p) => ({ ...p }));
    nextId = seed.length + 1;
  },
};

module.exports = store;
