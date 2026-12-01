"""Turn account offers into reminders without performing account actions."""
from dataclasses import dataclass
from datetime import datetime
import hashlib
from html import unescape
import re
from urllib.parse import parse_qs, urlparse

from .models import NZ, bag_name, timestamp


@dataclass(frozen=True)
class Promotion:
    uid: str
    summary: str
    description: str


def text(value):
    """Keep server copy as plain text in item descriptions."""
    return re.sub(r"<[^>]*>", "", unescape(str(value or ""))).strip()


def identity(*parts):
    return hashlib.sha256("\0".join(str(p) for p in parts).encode()).hexdigest()


def build_promotions(subscriptions, messages, today=None):
    """Include current offers, deduplicating retention offers across weeks."""
    today = today or datetime.now(NZ).date()
    orders = {}
    items = {}
    for subscription in subscriptions:
        number = str(subscription.get("subscriptionNumber", ""))
        bag = bag_name(subscription)
        for order in subscription.get("orders", []):
            day = timestamp((order.get("deliveryDate") or {}).get("actualDeliveryDate"))
            status = (order.get("orderStatus") or {}).get("styleTreatment", "").lower()
            if day is None or day.date() < today or status in ("delivered", "cancelled", "canceled"):
                continue
            week = order.get("deliveryWeek")
            orders[number, week] = (bag, day.date(), order)
            for notification in order.get("notifications", []):
                if notification.get("discriminator") != "PromoApplied":
                    continue
                label = ", ".join(text(v) for v in (notification.get("textArgs") or {}).values())
                label = label or text(notification.get("title")) or "Promotion applied"
                uid = identity("applied", number, week, label)
                items[uid] = Promotion(
                    uid, f"Review applied promotion: {label} — {bag}, {day.date().isoformat()}",
                    f"{label} is already attached to this delivery. Check the final discount and total "
                    "in My Food Bag before the order closes. No redemption is needed for this reminder."
                    + (" This delivery is currently skipped." if order.get("isSkipped") else ""),
                )

    for section in ("cancelSubscription", "deliveryActions"):
        for group in messages.get(section, []):
            number = str(group.get("subscriptionNumber", ""))
            context = orders.get((number, group.get("week")))
            if context is None:
                continue
            bag, day, order = context
            for message in group.get("messages", []):
                action = message.get("primaryCta") or {}
                query = parse_qs(urlparse(action.get("actionLink") or "").query)
                code = query.get("promoCode", [None])[0]
                body = text(message.get("body"))
                title = text(message.get("title"))
                terms = text(message.get("termsAndConditions"))
                if section == "cancelSubscription":
                    # Ignore generic cancellation screens which don't offer a promotion.
                    if action.get("name") != "Apply Promo to Delivery" and not code:
                        continue
                    linked = message.get("linkedCustomerMessageTriggerIds", [])
                    reasons = [text(t.get("name")) for t in group.get("triggers", [])
                               if t.get("triggerId") in linked and t.get("name")]
                    uid = identity("cancellation", number, message.get("customerMessageId"), body, code)
                    description = body + "\n\nHow to get it: In My Food Bag, open the subscription "
                    description += "cancellation flow and choose an applicable reason."
                    if reasons:
                        description += " The offer is linked to: " + "; ".join(reasons) + "."
                    description += f" If offered, select {text(action.get('copyText')) or 'the offer acceptance button'} "
                    description += "to accept the promotion. Do not complete cancellation to claim it."
                    if code:
                        description += f"\nReturned promotion code: {text(code)}."
                    description += "\nConditional offer: eligibility and terms must be confirmed in My Food Bag. "
                    description += "Checking off this item only changes this local list."
                    summary = f"Review cancellation offer — {bag}"
                else:
                    if group.get("messageTypeCode") != "SkipPrevention":
                        continue
                    # Only promo reminders, not every message used to discourage skipping.
                    if not any(word in (title + " " + body).lower() for word in ("promo", "discount", "voucher")):
                        continue
                    uid = identity("unused", number, group.get("week"), message.get("customerMessageId"), body)
                    summary = f"Review unused promo — {bag}, {day.isoformat()}"
                    description = f"{title}\n{body}\n\nOpen this delivery in the My Food Bag meal planner "
                    description += "and review the promotion before skipping. The message does not establish "
                    description += "a promotion expiry date."
                    if order.get("isSkipped"):
                        description += " This delivery is currently skipped."
                if terms:
                    description += "\n\nTerms: " + terms
                items[uid] = Promotion(uid, summary, description)
    return list(items.values())
