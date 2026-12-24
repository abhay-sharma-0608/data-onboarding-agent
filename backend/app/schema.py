"""The table every spreadsheet is mapped to. Edit this list to change the target."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Field:
    name: str
    description: str
    kind: str = "text"  # text | number | date | phone | email | pincode | gstin
    required: bool = False
    aliases: tuple[str, ...] = ()


FIELDS: tuple[Field, ...] = (
    Field("order_id", "Unique order, bill or invoice number", aliases=(
        "order no", "order number", "invoice no", "invoice number", "bill no", "bill number", "voucher no")),
    Field("order_date", "Date the order was placed", "date", True, (
        "date", "invoice date", "bill date", "date of order", "purchase date", "dt")),
    Field("customer_name", "Person or business that bought the goods", required=True, aliases=(
        "customer", "client", "client name", "party", "party name", "buyer", "buyer name", "name of customer")),
    Field("phone", "Customer phone number", "phone", aliases=(
        "phone no", "phone number", "mobile", "mobile no", "mobile number", "mob", "mob no", "contact no",
        "contact number", "whatsapp no", "telephone")),
    Field("email", "Customer email address", "email", aliases=("email id", "e mail", "mail id", "email address")),
    Field("address", "Street address", aliases=("customer address", "street", "delivery address", "shipping address")),
    Field("city", "City or town", aliases=("town", "city name")),
    Field("state", "Indian state or union territory", aliases=("state name",)),
    Field("pincode", "Six-digit Indian postal code", "pincode", aliases=(
        "pin", "pin code", "postal code", "zip", "zip code")),
    Field("gstin", "15-character GST registration number", "gstin", aliases=("gst", "gst no", "gst number", "gstin no")),
    Field("product_name", "Product or item sold", required=True, aliases=(
        "product", "item", "item name", "product description", "item description", "particulars", "goods")),
    Field("quantity", "Number of units sold", "number", True, (
        "qty", "qnty", "no of units", "units", "pcs", "order qty")),
    Field("unit_price", "Price of one unit", "number", aliases=(
        "price", "rate", "unit rate", "price per unit", "mrp", "selling price")),
    Field("total_amount", "Total value of the order line", "number", aliases=(
        "total", "amount", "amt", "total amt", "net amount", "grand total", "bill amount", "invoice value")),
    Field("payment_status", "Whether the order is paid, pending or partly paid", aliases=(
        "payment", "paid status", "payment state")),
)
BY_NAME = {f.name: f for f in FIELDS}
