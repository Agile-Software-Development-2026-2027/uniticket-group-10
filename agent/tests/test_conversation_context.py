import pytest
from pydantic import ValidationError
from unittest.mock import Mock

from app.client.api import UniTicketAPI
from app.client.context import ConversationContext, UserContext


def test_conversation_context_is_frozen_and_protects_its_field_mapping():
    user = UserContext(first_name="Ada", last_name="Rossi", email="ada@example.com",
                       identifier=1, is_employee=False)
    fields = {"subject": "Original"}
    context = ConversationContext(uniticket=Mock(spec=UniTicketAPI), user=user,
                                  category_id=12, form_fields=fields)
    with pytest.raises(ValidationError):
        context.category_id = 99
    with pytest.raises(ValidationError):
        context.user = user
    with pytest.raises(ValidationError):
        context.form_fields = {}
    with pytest.raises(TypeError):
        context.form_fields["subject"] = "Changed"
    fields["subject"] = "External change"
    assert context.form_fields["subject"] == "Original"
    assert context.model_dump(exclude={"uniticket"})["form_fields"] == {"subject": "Original"}
    empty = ConversationContext(uniticket=context.uniticket, user=user)
    with pytest.raises(TypeError):
        empty.form_fields["subject"] = "Changed"


def test_conversation_context_schema_excludes_runtime_client():
    schema = ConversationContext.model_json_schema()
    assert "uniticket" not in schema["properties"]
    assert "uniticket" not in schema.get("required", [])
    assert {"user", "category_id", "form_fields"} <= schema["properties"].keys()
