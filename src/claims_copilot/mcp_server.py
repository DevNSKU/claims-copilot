"""Let an AI assistant look at claims and policy clauses. It can only read.

It calls the REST API with your own API key, so the same login rules apply:
CLAIMS_API_KEY=<key> python -m claims_copilot.mcp_server
"""

import os
from typing import Any

import httpx2
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)
STATUS_FIELDS = ("claim_number", "status", "loss_date", "reported_amount", "currency", "updated_at")


def make_client() -> httpx2.Client:
    return httpx2.Client(
        base_url=os.environ.get("CLAIMS_API_URL", "http://localhost:8011"),
        headers={"Authorization": f"Bearer {os.environ.get('CLAIMS_API_KEY', '')}"},
        timeout=10,
    )


def make_server(client: httpx2.Client) -> MCPServer:
    server = MCPServer("Claims Copilot")

    def get(path: str, params: dict[str, Any]) -> Any:
        try:
            response = client.get(f"/api/v1{path}", params=params)
        except httpx2.HTTPError as error:
            raise ToolError("The claims API cannot be reached.") from error
        if response.status_code == 401:
            raise ToolError("The claims API refused the key. Set CLAIMS_API_KEY.")
        if response.is_error:
            raise ToolError(f"The claims API answered with status {response.status_code}.")
        return response.json()

    @server.tool(title="Search the policy", annotations=READ_ONLY)
    def search_policy(question: str, form_code: str = "HO-DEMO") -> dict[str, Any]:
        """Find the policy clauses that fit a question, with their exact wording."""
        if not form_code.replace("-", "").isalnum():
            raise ToolError("This is not a policy form code.")
        found: dict[str, Any] = get(f"/policy-forms/{form_code}/clauses", {"q": question})
        return found

    @server.tool(title="Get the status of a claim", annotations=READ_ONLY)
    def get_claim_status(claim_number: str) -> dict[str, Any]:
        """The status, loss date and amount of one claim, such as CLM-1001. No names."""
        page = get("/claims", {"q": claim_number, "limit": 100})
        for claim in page["items"]:
            if claim["claim_number"] == claim_number.strip().upper():
                return {name: claim[name] for name in STATUS_FIELDS}
        raise ToolError(f"There is no claim {claim_number}.")

    return server


if __name__ == "__main__":
    make_server(make_client()).run()
