# Stock management for the shop

The shop team needs to manage stock from the product list.

1. Search: the API lets clients search products by name (case-insensitive, part of the name is enough).
   The product page has a search box that filters the list as the user types.
2. Stock updates: the API lets clients set a product's stock. Stock must be a whole number of 0 or more;
   anything else is rejected with a clear validation error. Unknown products give a not-found error.
3. Stock status on the page: every product shows a badge: "Out of stock" when stock is 0,
   "Low stock" when stock is 1 to 5, and "In stock" otherwise.

Everything that works today must keep working.
