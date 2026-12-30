"""Client-level project intake, permission boundaries and offline acquisition."""

from typing import Any
from uuid import uuid4

import anyio
from mcp import Client

from geoproduct.acquisition import read_artifact
from geoproduct_mcp.server import create_server
from geoproduct_mcp.tools.common import ServerState

ANSWERS: dict[str, Any] = {
    "purpose": "Research facilities",
    "audience": "Reviewers",
    "area": {"bbox": [-1, 50, 1, 52]},
    "crs": "EPSG:4326",
    "layers": ["facilities"],
    "map_category": "professional",
    "style": "simple",
    "output": {"formats": ["png"], "resolution_dpi": 300},
    "quality": "coverage",
    "source_preferences": ["fixture"],
    "licensing": "test only",
    "attribution": "give credit",
    "budget": "zero",
    "privacy": "private",
    "external_services": "prohibited",
    "offline": True,
}


async def invoke(
    client: Client, tool: str, *, error: bool = False, **kwargs: Any
) -> dict[str, Any]:
    result = await client.call_tool(tool, kwargs)
    assert bool(result.is_error) == error, (tool, result.content)
    assert result.structured_content is not None
    return dict(result.structured_content)


async def setup(client: Client, offline: bool) -> str:
    draft = await invoke(
        client,
        "create_project_draft",
        name="Research",
        description="Research facilities",
        assumptions={"offline": "assumed"},
    )
    pid = draft["spec"]["project_id"]
    assert draft["spec"]["assumptions"] == {"offline": "assumed"}
    await invoke(client, "create_project", project_id=pid, revision=0, confirm=True, error=True)
    for field, value in (
        ANSWERS
        | {
            "offline": offline,
            "external_services": "prohibited" if offline else "approval_required",
        }
    ).items():
        draft = await invoke(
            client,
            "answer_project_question",
            project_id=pid,
            revision=draft["revision"],
            field=field,
            value=value,
        )
    assert not draft["questions"]
    assert not draft["spec"]["assumptions"]
    await invoke(client, "create_project", project_id=pid, revision=0, confirm=True, error=True)
    await invoke(client, "create_project", project_id=pid, revision=draft["revision"], error=True)
    saved = await invoke(
        client, "create_project", project_id=pid, revision=draft["revision"], confirm=True
    )
    assert saved == await invoke(client, "get_project", project_id=pid)
    return str(pid)


async def workflow(state: ServerState) -> None:
    async with Client(create_server(state, groups=["projects"])) as client:
        assert len((await client.list_tools()).tools) == 8
        prompt = await client.get_prompt(
            "plan_geographic_project", {"goal": "Research facilities offline"}
        )
        assert '"offline": true' in str(prompt.messages[0].content.text)  # type: ignore[union-attr]
        pid = await setup(client, True)
        source = {
            "source_id": "test",
            "name": "Synthetic",
            "publisher": "Example",
            "category": "synthetic",
            "location": "fixture",
            "connector": "offline-fixture",
            "coverage_bbox": ANSWERS["area"],
            "licence": {
                "identifier": "test",
                "access": "unrestricted",
                "credentials": "not_applicable",
                "attribution": "restricted",
                "attribution_text": "Credit Example",
            },
        }
        await invoke(client, "register_project_source", source=source)
        await invoke(client, "register_project_source", source=source, error=True)
        pin = await invoke(client, "associate_source", project_id=pid, source_id="test")
        assert pin == await invoke(client, "associate_source", project_id=pid, source_id="test")
        request = {
            "project_id": pid,
            "source_id": "test",
            "request_id": "request_" + uuid4().hex,
            "snapshot_digest": pin["digest"],
            "deadline_seconds": 30,
        }
        usage = {"attribution_provided": True}
        receipt = await invoke(client, "acquire_source", request=request, usage=usage)
        assert receipt == await invoke(client, "acquire_source", request=request, usage=usage)
        status = await invoke(
            client, "get_acquisition_status", project_id=pid, request_id=request["request_id"]
        )
        assert status["state"] == "validated"
        assert status["artifact_id"] == receipt["artifact_id"]
        artifact = read_artifact(state.workspace.path("projects", pid), receipt["artifact_id"])
        assert artifact.checksum == receipt["checksum"]
        assert artifact.snapshot_digest == pin["digest"]
        assert receipt["feature_count"] == 1
        denied = await invoke(
            client,
            "acquire_source",
            request=request | {"request_id": "request_" + uuid4().hex},
            usage={},
            error=True,
        )
        assert "policy_rejected" in str(denied)
        # Registration records uncertainty. Only policy can authorize acquisition.
        unknown = source | {"source_id": "unclear", "licence": {}}
        await invoke(client, "register_project_source", source=unknown)
        unclear = await invoke(client, "associate_source", project_id=pid, source_id="unclear")
        denied = await invoke(
            client,
            "acquire_source",
            request=request
            | {
                "request_id": "request_" + uuid4().hex,
                "source_id": "unclear",
                "snapshot_digest": unclear["digest"],
            },
            usage=usage,
            confirm=True,
            allow_network=True,
            error=True,
        )
        assert "policy_rejected" in str(denied)
        network = request | {"connector_id": "usgs-earthquake-feed"}
        denied = await invoke(
            client,
            "acquire_source",
            request=network,
            usage={},
            allow_network=True,
            confirm=True,
            error=True,
        )
        assert "policy forbids" in str(denied)
        online = await setup(client, False)
        for connector in ("usgs-earthquake-feed", "overture"):
            for flag in ("confirm", "allow_network"):
                denied = await invoke(
                    client,
                    "acquire_source",
                    request=network | {"project_id": online, "connector_id": connector},
                    usage={},
                    error=True,
                    **{flag: True},
                )
                assert "require allow_network" in str(denied)
        for location in ("project:../outside", "/outside/secret", "project:/absolute"):
            await invoke(
                client,
                "register_project_source",
                source=source
                | {"source_id": "unsafe", "connector": "local-geojson", "location": location},
                error=True,
            )
        assert not state.workspace.path("project-sources", "unsafe.json").exists()


def test_projects(state: ServerState) -> None:
    anyio.run(workflow, state)


def test_project_routing_and_scope(state: ServerState) -> None:
    from geoproduct.routing import route

    async def check() -> None:
        async with Client(create_server(state, groups=["quality"])) as client:
            assert "create_project" not in [t.name for t in (await client.list_tools()).tools]
            assert not (await client.list_prompts()).prompts
        async with Client(create_server(state, groups=["projects"])) as client:
            goal = "Start an offline project"
            expected = route(goal, {}, {"create_project_draft"}, cli=False, server=False)
            assert expected["components"] == ["mcp:create_project_draft"]
            response = await client.get_prompt("plan_geographic_project", {"goal": goal})
            assert "mcp:create_project_draft" in str(response.messages[0].content)
            overture = await client.get_prompt(
                "plan_geographic_project", {"goal": "Get Overture places"}
            )
            assert '"intent": "overture"' in str(overture.messages[0].content)
            assert "pinned release" in str(overture.messages[0].content)
            await invoke(
                client,
                "create_project_draft",
                name="Example",
                description=goal,
                assumptions={"project_id": "unsafe"},
                error=True,
            )
            await invoke(
                client,
                "acquire_source",
                request={
                    "project_id": "../other",
                    "source_id": "source",
                    "snapshot_digest": "0" * 64,
                    "deadline_seconds": 1,
                },
                usage={},
                error=True,
            )

    anyio.run(check)
