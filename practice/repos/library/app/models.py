from pydantic import BaseModel, Field


class BookIn(BaseModel):
    title: str = Field(min_length=1)
    author: str = Field(min_length=1)
    copies: int = Field(ge=1)


class Book(BookIn):
    id: int
    available: int
