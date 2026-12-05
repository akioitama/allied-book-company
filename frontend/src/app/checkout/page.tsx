"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { EmptyState } from "@/components/ui/EmptyState";
import { PaymentDetails } from "@/components/checkout/PaymentDetails";
import { PaymentScreenshotField } from "@/components/checkout/PaymentScreenshotField";
import { formatPrice, cn } from "@/lib/utils";
import { cartPricing } from "@/lib/shipping";
import { sendOrderEmail, type PaymentScreenshot } from "@/lib/orders/notify";
import {
  PAYMENT_OPTIONS,
  type PaymentOptionId,
} from "@/lib/orders/payment";
import { isEbookItem, useCartStore } from "@/lib/store/cart";

const steps = [
  { id: 1, label: "Shipping" },
  { id: 2, label: "Review order" },
  { id: 3, label: "Place order" },
];

/** Read the receipt as raw base64 (no `data:` prefix) for the JSON order body. */
function fileToBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const result = String(reader.result ?? "");
      const comma = result.indexOf(",");
      resolve(comma >= 0 ? result.slice(comma + 1) : result);
    };
    reader.onerror = () => reject(reader.error ?? new Error("Unreadable file"));
    reader.readAsDataURL(file);
  });
}

export default function CheckoutPage() {
  const router = useRouter();
  const items = useCartStore((s) => s.items);
  const clear = useCartStore((s) => s.clear);
  const [step, setStep] = useState(1);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [form, setForm] = useState({
    name: "",
    line1: "",
    city: "",
    region: "",
    postal: "",
    country: "Pakistan",
    email: "",
    phone: "",
  });
  const [chosenPayment, setChosenPayment] = useState<
    "cash_on_delivery" | "upfront"
  >("cash_on_delivery");
  // Which upfront channel the customer paid into (JazzCash / Easypaisa / UBL).
  const [paymentAccount, setPaymentAccount] = useState<PaymentOptionId>(
    PAYMENT_OPTIONS[0]?.id ?? "jazzcash"
  );
  // Required proof of payment for upfront orders.
  const [receipt, setReceipt] = useState<File | null>(null);
  const [showReceiptError, setShowReceiptError] = useState(false);

  // E-books force upfront payment; the choice is made on derived state so a
  // previously selected "cash on delivery" can never survive an e-book.
  const pricing = cartPricing(
    items.map((i) => ({
      price_cents: i.price_cents,
      quantity: i.quantity,
      is_ebook: isEbookItem(i),
    }))
  );
  const upfrontOnly = pricing.payment === "upfront";
  const paymentMethod = upfrontOnly ? "upfront" : chosenPayment;
  const subtotal = pricing.subtotalCents;
  const delivery = pricing.deliveryCents;
  const grandTotal = pricing.totalCents;

  if (items.length === 0) {
    return (
      <div className="mx-auto max-w-6xl px-5 py-16 md:px-8">
        <EmptyState
          title="Nothing to check out"
          body="Your cart is empty. Add books from the shop first."
          ctaHref="/shop"
          ctaLabel="Browse the shop"
        />
      </div>
    );
  }

  async function handlePlaceOrder() {
    // Upfront orders cannot be placed without the payment screenshot; surface
    // the upload field's error instead of sending an unverifiable order.
    if (paymentMethod === "upfront" && !receipt) {
      setShowReceiptError(true);
      setError("Please upload your payment screenshot to confirm this order.");
      return;
    }

    setLoading(true);
    setError(null);

    let screenshot: PaymentScreenshot | null = null;
    try {
      if (paymentMethod === "upfront" && receipt) {
        screenshot = {
          name: receipt.name,
          mime: receipt.type,
          base64: await fileToBase64(receipt),
        };
      }
    } catch {
      setError("Could not read the payment screenshot. Please choose it again.");
      setLoading(false);
      return;
    }

    // Snapshot the order first so a failed send never costs the customer their cart.
    const payload = {
      items: items.map((i) => ({
        title: i.title,
        author: i.author,
        quantity: i.quantity,
        price_cents: i.price_cents,
        is_ebook: isEbookItem(i),
        isbn: i.isbn ?? null,
        book_id: i.bookId,
      })),
      shipping: form,
      payment_method: paymentMethod,
      payment_account: paymentMethod === "upfront" ? paymentAccount : null,
      screenshot,
      subtotal_cents: subtotal,
      delivery_cents: delivery,
      total_cents: grandTotal,
    };

    try {
      const result = await sendOrderEmail(payload);

      if (!result.ok) {
        setError(result.error);
        return;
      }

      clear();
      // `via=manual` tells the success page whether the store actually got the
      // email, so it never claims "sent" when it was not. `order` carries the
      // same number printed on that email so the customer can quote it.
      const query = new URLSearchParams();
      if (result.needsActivation) query.set("via", "manual");
      if (result.orderNumber) query.set("order", result.orderNumber);
      const search = query.toString();
      router.push(`/checkout/success${search ? `?${search}` : ""}`);
    } catch {
      setError(
        "Could not send your order. Please check your connection and try again."
      );
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="mx-auto max-w-3xl px-5 py-14 md:px-8">
      <p className="eyebrow mb-3">Checkout</p>
      <h1 className="font-display text-4xl text-ink">Checkout</h1>

      <ol className="mt-8 flex flex-wrap gap-3">
        {steps.map((s) => (
          <li
            key={s.id}
            className={cn(
              "border px-3 py-2 font-label text-[0.62rem] uppercase tracking-[0.16em]",
              step === s.id
                ? "border-oxblood bg-oxblood text-parchment"
                : step > s.id
                  ? "border-forest text-forest"
                  : "border-brass/40 text-ink-soft"
            )}
          >
            {String(s.id).padStart(2, "0")} · {s.label}
          </li>
        ))}
      </ol>

      <div className="mt-4 hidden h-px w-full bg-[repeating-linear-gradient(90deg,#B08D57_0_6px,transparent_6px_12px)] sm:block" />

      {step === 1 && (
        <form
          className="map-panel mt-8 grid gap-4 p-6 sm:grid-cols-2"
          onSubmit={(e) => {
            e.preventDefault();
            setStep(2);
          }}
        >
          {(
            [
              ["name", "Full name", "text"],
              ["email", "Email", "email"],
              ["phone", "Phone", "tel"],
              ["line1", "Address", "text"],
              ["city", "City", "text"],
              ["region", "State / Region", "text"],
              ["postal", "Postal code", "text"],
              ["country", "Country", "text"],
            ] as const
          ).map(([key, label, type]) => (
            <label
              key={key}
              className={
                key === "line1" || key === "email" || key === "name"
                  ? "sm:col-span-2"
                  : ""
              }
            >
              <span className="eyebrow">{label}</span>
              <input
                required={key !== "phone"}
                type={type}
                value={form[key]}
                onChange={(e) => setForm({ ...form, [key]: e.target.value })}
                className="mt-2 w-full border border-brass/40 bg-parchment px-3 py-2 font-body outline-none focus:border-oxblood"
              />
            </label>
          ))}
          <button
            type="submit"
            className="label-caps mt-2 border border-oxblood bg-oxblood px-5 py-3 text-[0.7rem] text-parchment sm:col-span-2"
          >
            Continue to review
          </button>
        </form>
      )}

      {step === 2 && (
        <div className="map-panel mt-8 p-6">
          <ul className="space-y-3">
            {items.map((item) => {
              const ebook = isEbookItem(item);
              return (
                <li
                  key={item.bookId}
                  className="flex justify-between gap-4 border-b border-brass/25 pb-3"
                >
                  <span className="font-body">
                    {item.title} × {item.quantity}
                    {ebook ? (
                      <span className="ml-2 font-label text-[0.58rem] uppercase tracking-[0.14em] text-forest">
                        E-book
                      </span>
                    ) : null}
                  </span>
                  <span className="font-display">
                    {formatPrice(item.price_cents * item.quantity)}
                  </span>
                </li>
              );
            })}
          </ul>
          <div className="mt-6 space-y-2 font-body text-ink-soft">
            <div className="flex justify-between">
              <span>Subtotal</span>
              <span>{formatPrice(subtotal)}</span>
            </div>
            <div className="flex justify-between">
              <span>Delivery</span>
              <span>{delivery > 0 ? formatPrice(delivery) : "Free"}</span>
            </div>
          </div>
          <p className="mt-4 flex justify-between font-display text-2xl text-ink">
            <span>Total</span>
            <span>{formatPrice(grandTotal)}</span>
          </p>
          <p className="mt-2 font-body text-sm text-ink-soft">{pricing.deliveryNote}</p>
          {upfrontOnly ? (
            <p className="mt-2 font-body text-sm text-ink-soft">
              This order includes an e-book, so it must be paid upfront.
            </p>
          ) : null}
          <div className="mt-6 flex flex-wrap gap-3">
            <button
              type="button"
              onClick={() => setStep(1)}
              className="label-caps border border-brass/40 px-5 py-3 text-[0.7rem]"
            >
              Back
            </button>
            <button
              type="button"
              onClick={() => setStep(3)}
              className="label-caps border border-oxblood bg-oxblood px-5 py-3 text-[0.7rem] text-parchment"
            >
              Confirm order
            </button>
          </div>
        </div>
      )}

      {step === 3 && (
        <div className="map-panel mt-8 p-6">
          <p className="eyebrow">Payment method</p>
          <div className="mt-3 grid gap-3 sm:grid-cols-2">
            {!upfrontOnly && (
              <label
                className={cn(
                  "flex cursor-pointer items-start gap-3 border px-4 py-3 transition",
                  paymentMethod === "cash_on_delivery"
                    ? "border-oxblood bg-oxblood/5"
                    : "border-brass/40 hover:border-oxblood/50"
                )}
              >
                <input
                  type="radio"
                  name="payment"
                  className="mt-1"
                  checked={paymentMethod === "cash_on_delivery"}
                  onChange={() => setChosenPayment("cash_on_delivery")}
                />
                <span>
                  <span className="block font-display text-lg text-ink">
                    Cash on delivery
                  </span>
                  <span className="mt-0.5 block font-body text-sm text-ink-soft">
                    Pay when your order arrives
                  </span>
                </span>
              </label>
            )}
            <label
              className={cn(
                "flex cursor-pointer items-start gap-3 border px-4 py-3 transition",
                paymentMethod === "upfront"
                  ? "border-oxblood bg-oxblood/5"
                  : "border-brass/40 hover:border-oxblood/50"
              )}
            >
              <input
                type="radio"
                name="payment"
                className="mt-1"
                checked={paymentMethod === "upfront"}
                onChange={() => setChosenPayment("upfront")}
              />
              <span>
                <span className="block font-display text-lg text-ink">
                  Upfront
                </span>
                <span className="mt-0.5 block font-body text-sm text-ink-soft">
                  Pay before delivery — JazzCash, Easypaisa or UBL transfer
                </span>
              </span>
            </label>
          </div>

          {upfrontOnly ? (
            <p className="mt-4 border border-forest/40 bg-forest/5 px-3 py-2 font-body text-sm text-ink">
              This order includes an e-book, so it must be paid upfront — cash on
              delivery is not available.
            </p>
          ) : null}

          {paymentMethod === "upfront" ? (
            <div className="mt-6">
              <PaymentDetails />

              <fieldset className="mt-5">
                <legend className="eyebrow">
                  Which account did you pay into?
                </legend>
                <div className="mt-2 grid gap-2 sm:grid-cols-3">
                  {PAYMENT_OPTIONS.map((option) => (
                    <label
                      key={option.id}
                      className={cn(
                        "flex cursor-pointer items-center gap-2 border px-3 py-2 font-body text-sm transition",
                        paymentAccount === option.id
                          ? "border-oxblood bg-oxblood/5 text-ink"
                          : "border-brass/40 text-ink-soft hover:border-oxblood/50"
                      )}
                    >
                      <input
                        type="radio"
                        name="payment_account"
                        value={option.id}
                        checked={paymentAccount === option.id}
                        onChange={() => setPaymentAccount(option.id)}
                      />
                      {option.title}
                    </label>
                  ))}
                </div>
              </fieldset>

              <div className="mt-5">
                <PaymentScreenshotField
                  file={receipt}
                  onChange={(file) => {
                    setReceipt(file);
                    if (file) setShowReceiptError(false);
                  }}
                  showError={showReceiptError}
                  disabled={loading}
                />
              </div>
            </div>
          ) : null}

          <p className="mt-6 font-body text-lg leading-relaxed text-ink-soft">
            Your order will be placed and our team will contact you for further
            assistance.
          </p>
          {error && (
            <p className="mt-4 border border-oxblood/40 bg-oxblood/5 px-3 py-2 font-body text-sm text-ink">
              {error}
            </p>
          )}
          <div className="mt-6 flex flex-wrap gap-3">
            <button
              type="button"
              onClick={() => setStep(2)}
              className="label-caps border border-brass/40 px-5 py-3 text-[0.7rem]"
            >
              Back
            </button>
            <button
              type="button"
              disabled={loading}
              onClick={handlePlaceOrder}
              className="label-caps border border-oxblood bg-oxblood px-5 py-3 text-[0.7rem] text-parchment disabled:opacity-60"
            >
              {loading ? "Placing order…" : "Place order"}
            </button>
          </div>
          <p className="mt-4">
            <Link href="/cart" className="font-body text-ink-soft underline">
              Return to cart
            </Link>
          </p>
        </div>
      )}
    </div>
  );
}
