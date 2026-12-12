import pytest
from pydantic import ValidationError
from unittest.mock import Mock

from app.client.api import UniTicketAPI
from app.client.context import ConversationContext, UserContext


def test_conversation_context_is_frozen():
    user = UserContext(first_name="Ada", last_name="Rossi", email="ada@example.com",
                       identifier=1, is_employee=False)
    context = ConversationContext(uniticket=Mock(spec=UniTicketAPI), user=user,
                                  category_id=12)
    with pytest.raises(ValidationError):
        context.category_id = 99
    with pytest.raises(ValidationError):
        context.user = user


def test_conversation_context_schema_excludes_runtime_client_and_form_fields():
    schema = ConversationContext.model_json_schema()
    assert "uniticket" not in schema["properties"]
    assert "uniticket" not in schema.get("required", [])
    assert "form_fields" not in schema["properties"]
    assert {"user", "category_id"} <= schema["properties"].keys()