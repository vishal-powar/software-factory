"""EXAMPLE tests in the house style: one test per acceptance criterion, named after it."""


def test_example_create_item_returns_201(client):
    r = client.post("/items", json={"name": "pen"})
    assert r.status_code == 201
    assert r.json()["name"] == "pen" and isinstance(r.json()["id"], int)


def test_example_empty_name_is_rejected_with_standard_error(client):
    r = client.post("/items", json={"name": ""})
    assert r.status_code == 422
    assert r.json()["code"] == "validation_error"


def test_example_unknown_item_returns_404(client):
    r = client.get("/items/999")
    assert r.status_code == 404 and r.json()["code"] == "not_found"
