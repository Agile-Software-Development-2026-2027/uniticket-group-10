"""Map the Django-enriched AG-UI request payload to conversation context data."""

from typing import Any

from ..client.context import TaxpayerData, UserContext


def _to_category_id(raw: Any) -> int | None:
    if raw in (None, "") or isinstance(raw, bool):
        return None
    try:
        parsed = int(raw)
        return parsed if parsed > 0 else None
    except (TypeError, ValueError):
        return None


def map_conversation_context(request_data: dict[str, Any]) -> dict[str, Any]:
    user_ctx_data = request_data.get("user") or {}

    raw_taxpayer_data = user_ctx_data.get("taxpayer_data")
    taxpayer_data = TaxpayerData.model_validate(raw_taxpayer_data) if raw_taxpayer_data is not None else None

    category_id = _to_category_id(request_data.get("category_id"))
    raw_form_fields = request_data.get("form_fields")
    form_fields = dict(raw_form_fields) if (category_id is not None and isinstance(raw_form_fields, dict)) else {}

    return {
        "user": UserContext(
            first_name=user_ctx_data.get("first_name") or "",
            last_name=user_ctx_data.get("last_name") or "",
            email=user_ctx_data.get("email") or "",
            taxpayer_data=taxpayer_data,
            identifier=user_ctx_data.get("identifier") or 0,
            is_employee=bool(user_ctx_data.get("is_employee", False)),
        ),
        "category_id": category_id,
        "form_fields": form_fields,
    }
