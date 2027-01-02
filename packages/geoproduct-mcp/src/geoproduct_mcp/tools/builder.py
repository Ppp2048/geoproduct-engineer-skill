"""Only the builder group accepts inline local project briefs."""

from typing import Annotated

from mcp.server.mcpserver import MCPServer
from mcp_types import CallToolResult, ToolAnnotations

from geoproduct.builder import Brief, Plan, Receipt, build, preview
from geoproduct_mcp.calls import call
from geoproduct_mcp.tools.common import Done, Job, ServerState, stop_if_cancelled
from geoproduct_mcp.tools.projects import _checked


def register_builder(server: MCPServer, state: ServerState) -> None:
    @server.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    async def preview_local_project(brief: Brief) -> Annotated[CallToolResult, Plan]:
        """Show questions, use conditions and the approval digest. No files or network."""
        return await call(
            lambda job: _checked(
                lambda _: Done(preview(brief), "Review the proposal before approval."), job
            )
        )

    @server.tool(
        annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)
    )
    async def build_local_project(
        brief: Brief, approval: str
    ) -> Annotated[CallToolResult, Receipt]:
        """After user approval, create a new offline project from the exact reviewed brief."""

        def execute(job: Job) -> Done:
            receipt = build(state.workspace.root, brief, approval, cancelled=job.cancel.is_set)
            stop_if_cancelled(job)
            return Done(receipt, "Validated local project with portable replay.")

        return await call(lambda job: _checked(execute, job))
