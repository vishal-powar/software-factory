def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_lists_all_books(client):
    res = client.get("/books")
    assert res.status_code == 200
    assert len(res.json()) == 3


def test_filters_books_by_author(client):
    res = client.get("/books", params={"author": "martin fowler"})
    assert [b["title"] for b in res.json()] == ["Refactoring"]


def test_unknown_book_is_not_found(client):
    res = client.get("/books/99")
    assert res.status_code == 404
    assert res.json()["code"] == "not_found"


def test_creates_a_book_with_all_copies_available(client):
    res = client.post("/books", json={"title": "Domain-Driven Design", "author": "Eric Evans", "copies": 2})
    assert res.status_code == 201
    assert res.json()["available"] == 2


def test_rejects_a_book_without_copies(client):
    res = client.post("/books", json={"title": "X", "author": "Y", "copies": 0})
    assert res.status_code == 422
    assert res.json()["code"] == "validation_error"
