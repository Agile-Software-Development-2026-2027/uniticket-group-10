from app.client.context import ConversationContext


def test_conversation_context_schema_excludes_runtime_client():
    schema = ConversationContext.model_json_schema()
    assert "uniticket" not in schema["properties"]
    assert "uniticket" not in schema.get("required", [])
    assert {"user", "category_id", "form_fields"} <= schema["properties"].keys()
