// In-memory data. reset() empties it (tests call it before every test).
let items = [];
let nextId = 1;

function reset() {
  items = [];
  nextId = 1;
}

function listItems() {
  return items;
}

function addItem(name) {
  const item = { id: nextId++, name };
  items.push(item);
  return item;
}

module.exports = { reset, listItems, addItem };
