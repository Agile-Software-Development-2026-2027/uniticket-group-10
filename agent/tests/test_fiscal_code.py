import json

import pytest
from pydantic import ValidationError
from fastapi.testclient import TestClient

from app.client.context import TaxpayerData
from app.client.context import UserContext


@pytest.fixture
def taxpayer_data():
    return {
        "taxpayer_id": "CCCFBA85D03L219P",
        "date": "1985-04-03",
        "gender": "male",
        "province": "TO",
        "city": "Torino",
        "country": "Italia",
    }


def test_validates_data_received_from_django(taxpayer_data):
    assert TaxpayerData.model_validate(taxpayer_data).model_dump() == taxpayer_data


def test_rejects_incomplete_taxpayer_data():
    with pytest.raises(ValidationError):
        TaxpayerData.model_validate({"taxpayer_id": "CCCFBA85D03L219P"})


def test_user_prompt_includes_descriptions_and_values_without_full_schema(taxpayer_data):
    user = UserContext(first_name="Fabio", last_name="Caccamo", email="fabio@example.com",
                       identifier=1, is_employee=False,
                       taxpayer_data=TaxpayerData.model_validate(taxpayer_data))
    prompt = user.as_context()
    context = json.loads(prompt)
    assert context == {
        name: {"value": value, "description": UserContext.model_fields[name].description}
        if UserContext.model_fields[name].description is not None else value
        for name, value in user.model_dump(mode="json").items()
    }
    assert "schema" not in context
    assert context["taxpayer_data"]["value"] == taxpayer_data
    assert context["first_name"] == "Fabio"
    assert "Italian tax code" in context["taxpayer_data"]["description"]
    assert '"description": null' not in prompt
    user = user.model_copy(update={"taxpayer_data": None})
    assert json.loads(user.as_context())["taxpayer_data"]["value"] is None



def test_endpoint_rejects_invalid_taxpayer_data_before_streaming():
    from app.main import app

    with TestClient(app) as client:
        response = client.post("/conversation", headers={"Cookie": "sessionid=session"}, json={
            "threadId": "thread", "runId": "run", "state": {}, "messages": [],
            "tools": [], "context": [], "forwardedProps": {},
            "user": {"taxpayer_data": {"gender": "invalid"}},
        })
    assert response.status_code == 422
    assert response.json()["detail"] == "Invalid conversation context"


def test_user_and_taxpayer_data_are_immutable(taxpayer_data):
    user = UserContext(first_name="Fabio", last_name="Caccamo", email="fabio@example.com",
                       identifier=1, is_employee=False,
                       taxpayer_data=TaxpayerData.model_validate(taxpayer_data))
    with pytest.raises(ValidationError):
        user.first_name = "Changed"
    with pytest.raises(ValidationError):
        user.taxpayer_data = None
    with pytest.raises(ValidationError):
        user.taxpayer_data.country = "Changed"
