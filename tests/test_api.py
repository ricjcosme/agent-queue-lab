import asyncio
from unittest.mock import Mock
from uuid import uuid4

import httpx

from agent_queue import api
from agent_queue.model import Conflict


def test_dashboard_and_validation(monkeypatch):
    fake = Mock()
    monkeypatch.setattr(api, "store", fake)

    async def exercise():
        transport = httpx.ASGITransport(app=api.app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            assert (await client.get("/")).status_code == 200
            assert (await client.get("/static/app.js")).status_code == 200
            response = await client.post("/api/workflows", json={"max_claims": 0})
            assert response.status_code == 422
            fake.submit.assert_not_called()

            wid = uuid4()
            fake.submit.return_value = wid
            response = await client.post("/api/workflows", json={})
            assert response.status_code == 201
            assert response.json()["id"] == str(wid)
            assert fake.submit.call_args.kwargs["profile"] == "durable"

    asyncio.run(exercise())


def test_conflict_returns_409(monkeypatch):
    fake = Mock()
    fake.approve.side_effect = Conflict("proposal digest mismatch")
    monkeypatch.setattr(api, "store", fake)

    async def exercise():
        transport = httpx.ASGITransport(app=api.app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            response = await client.post(
                f"/api/workflows/{uuid4()}/approve",
                json={"proposal_digest": "0" * 64, "actor": "operator"},
            )
            assert response.status_code == 409

    asyncio.run(exercise())
