from typing import Optional

from pydantic import BaseModel, Field


class BookCategoryOut(BaseModel):
    """One category/subject shelf a book is assigned to."""

    id: str
    # Full label from `categories.name`, e.g. "Science & Technology · Veterinary Science".
    name: str
    slug: str
    # Parent shelf label from the taxonomy, e.g. "Science & Technology".
    parent: Optional[str] = None
    # Leaf label without the parent, e.g. "Veterinary Science".
    leaf: Optional[str] = None
    # Parent shelf slug, e.g. "science-and-technology".
    parent_slug: Optional[str] = None
    # True for a top-level shelf with no parent.
    is_root: bool = False


class BookOut(BaseModel):
    id: str
    slug: str
    title: str
    author: str
    description: Optional[str] = None
    price_cents: int
    cover_image_url: Optional[str] = None
    category_id: Optional[str] = None
    stock: int = 0
    is_featured: bool = False
    waypoint_order: Optional[int] = None
    isbn: Optional[str] = None
    # Every category/subject shelf this book is assigned to. `category_id`
    # above remains the single primary shelf for backward compatibility.
    categories: list[BookCategoryOut] = Field(default_factory=list)


class BookCreateIn(BaseModel):
    title: str
    author: str
    description: Optional[str] = None
    price_cents: int = Field(ge=0)
    category_id: Optional[str] = None
    stock: int = 0
    is_featured: bool = False
    waypoint_order: Optional[int] = None
    isbn: Optional[str] = None
    slug: Optional[str] = None
    # If omitted, Google Books cover is fetched automatically
    cover_image_url: Optional[str] = None


class CoverRefreshOut(BaseModel):
    id: str
    cover_image_url: Optional[str] = None
    found: bool


class CategoryOut(BaseModel):
    id: str
    slug: str
    name: str
    coordinate_label: Optional[str] = None
    description: Optional[str] = None


class CartLineIn(BaseModel):
    book_id: str
    quantity: int = Field(ge=1, le=20)


class ShippingAddress(BaseModel):
    name: str
    line1: str
    city: str
    region: str
    postal: str
    country: str
    email: Optional[str] = None


class CheckoutSessionIn(BaseModel):
    items: list[CartLineIn]
    shipping_address: ShippingAddress
    success_url: str
    cancel_url: str


class CheckoutSessionOut(BaseModel):
    url: Optional[str] = None
    demo_order_id: Optional[str] = None


class MembershipJoinIn(BaseModel):
    tier: str = "standard"


class OrderOut(BaseModel):
    id: str
    status: str
    total_cents: int
    shipping_address: Optional[dict] = None
    created_at: Optional[str] = None
    items: list[dict] = []
