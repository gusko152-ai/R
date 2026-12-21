"""
KEMTIZ FunPay plugin template.

Install this file from the Plugins tab. Python plugins execute with the permissions
of the current Windows user. Only install code from authors you trust.
"""

PLUGIN = {
    "id": "welcome_reply",
    "name": "Welcome reply",
    "version": "1.0.0",
    "description": "Example command replies for FunPay chats",
    "permissions": ["messages:read", "messages:send", "orders:read"],
}


def on_message(message, context):
    text = (getattr(message, "text", "") or "").strip().lower()

    if text in {"/start", "/buy", "как купить"}:
        buyer = context.get("buyer", "покупатель")
        return (
            f"Здравствуйте, {buyer}! Перед оплатой проверьте описание и регион товара. "
            "После оплаты следуйте инструкции в заказе."
        )

    return None


def on_order(order, context):
    # Return a message to send after a new order, or None to do nothing.
    return None


def generate_listing(facts):
    # Optional: return all four RU/EN fields to replace the external AI provider.
    # Required keys: short_ru, description_ru, short_en, description_en.
    # Return None to use the AI provider configured in KEMTIZ settings.
    return None
