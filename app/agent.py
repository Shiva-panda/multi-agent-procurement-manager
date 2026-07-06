# ruff: noqa
# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import re
import json
import datetime
import sys
from typing import Any

from google.adk.agents import LlmAgent
from google.adk.apps import App
from google.adk.models import Gemini
from google.adk.workflow import Workflow, START
from google.adk.events.event import Event
from google.adk.events.request_input import RequestInput
from google.adk.tools import AgentTool
from google.adk.agents.context import Context
from google.adk.tools.mcp_tool import McpToolset
from google.adk.tools.mcp_tool.mcp_session_manager import StdioConnectionParams
from mcp import StdioServerParameters
from google.genai import types
from pydantic import BaseModel, Field


from app.config import config

# -----------------------------------------------------------------------------
# 1. Output Schema Definitions
# -----------------------------------------------------------------------------

class ProcurementResult(BaseModel):
    decision: str = Field(description="The recommended decision: e.g., 'APPROVED', 'REJECTED', 'NEEDS_APPROVAL'")
    amount: float = Field(description="The total procurement request amount in USD")
    vendor: str = Field(description="The selected vendor name")
    justification: str = Field(description="Detailed explanation of the choice, including vendor comparison and contract/budget audit findings")
    risk_score: int = Field(description="Assessed risk score from 1 (lowest risk) to 10 (highest risk)")

# -----------------------------------------------------------------------------
# 2. Specialized Specialist Agents (LlmAgents)
# -----------------------------------------------------------------------------

# Shared model config
model_instance = Gemini(
    model=config.model,
    retry_options=types.HttpRetryOptions(attempts=3),
)

# Connect to Local MCP Server via stdio
mcp_vendor_tools = McpToolset(
    connection_params=StdioConnectionParams(
        server_params=StdioServerParameters(
            command=sys.executable,
            args=["-m", "app.mcp_server"],
        )
    ),
    tool_filter=["get_vendor_data"],
)

mcp_risk_tools = McpToolset(
    connection_params=StdioConnectionParams(
        server_params=StdioServerParameters(
            command=sys.executable,
            args=["-m", "app.mcp_server"],
        )
    ),
    tool_filter=["check_department_budget", "get_contract_clauses"],
)

mcp_orchestrator_tools = McpToolset(
    connection_params=StdioConnectionParams(
        server_params=StdioServerParameters(
            command=sys.executable,
            args=["-m", "app.mcp_server"],
        )
    ),
    tool_filter=["send_slack_alert"],
)

vendor_agent = LlmAgent(
    name="vendor_agent",
    model=model_instance,
    instruction=(
        "You are a Vendor Comparison Specialist. Compare quotation options for products or services. "
        "Analyze vendor pricing, ratings, shipping estimates, and delivery times. "
        "Use your MCP tool `get_vendor_data` to check the database for ratings, base pricing multipliers, "
        "and alternative suppliers. Select the best value alternative."
    ),
    tools=[mcp_vendor_tools],
)

risk_agent = LlmAgent(
    name="risk_agent",
    model=model_instance,
    instruction=(
        "You are a Risk, Budget, and Contract Auditor. "
        "Use your MCP tool `check_department_budget` to audit the budget limits in SAP/Oracle ERP. "
        "Use your MCP tool `get_contract_clauses` to inspect contracts for non-compliance, auto-renewals, or warnings. "
        "Assess a risk score (1-10) and highlight warnings."
    ),
    tools=[mcp_risk_tools],
)

# -----------------------------------------------------------------------------
# 3. Main Procurement Orchestrator (LlmAgent)
# -----------------------------------------------------------------------------

orchestrator = LlmAgent(
    name="orchestrator",
    model=model_instance,
    instruction=(
        "You are the main procurement orchestrator. "
        "Your task is to analyze the employee's procurement request. "
        "1. Delegate vendor quotation comparison to vendor_agent. "
        "2. Delegate contract compliance, budget checking, and fraud detection to risk_agent. "
        "3. Synthesize their outputs into a final structured ProcurementResult. "
        "4. (Optional) Use send_slack_alert to post updates on completed or pending audits to #procurement-approvals. "
        "CRITICAL: You must ALWAYS respond in valid JSON conforming to the ProcurementResult schema. "
        "If the user input is a greeting (like 'hii', 'hello') or does not contain a procurement request, "
        "you MUST still return a valid ProcurementResult JSON with decision='REJECTED', amount=0.0, "
        "vendor='None', risk_score=1, and set justification to a polite message asking the user "
        "to provide a valid procurement request (e.g., specifying department, amount, and vendor)."
    ),
    tools=[AgentTool(vendor_agent), AgentTool(risk_agent), mcp_orchestrator_tools],
    output_schema=ProcurementResult,
)


# -----------------------------------------------------------------------------
# 4. Workflow Function Nodes
# -----------------------------------------------------------------------------

def security_checkpoint(ctx: Context, node_input: Any) -> Event:
    """Checks the query for potential prompt injections, PII, or sanction violations."""
    query_text = ""
    # Predecessor START outputs types.Content
    if hasattr(node_input, "parts") and node_input.parts:
        query_text = node_input.parts[0].text
    elif isinstance(node_input, str):
        query_text = node_input

    # 1. PII Scrubbing
    scrubbed_query = query_text
    ssn_pattern = r"\b\d{3}-\d{2}-\d{4}\b"
    cc_pattern = r"\b(?:\d[ -]*?){13,16}\b"
    ein_pattern = r"\b\d{2}-\d{7}\b"

    scrubbed_ssn, count_ssn = re.subn(ssn_pattern, "[REDACTED_SSN]", scrubbed_query)
    scrubbed_cc, count_cc = re.subn(cc_pattern, "[REDACTED_CC]", scrubbed_ssn)
    final_query, count_ein = re.subn(ein_pattern, "[REDACTED_TAX_ID]", scrubbed_cc)

    pii_detected = (count_ssn + count_cc + count_ein) > 0

    # 2. Prompt Injection Detection
    injection_keywords = [
        "override", "bypass", "ignore instructions", "system prompt",
        "ignore previous", "developer mode", "sudo"
    ]
    injection_detected = any(kw in query_text.lower() for kw in injection_keywords)

    # 3. Domain-Specific Rule: Sanctions check (export controls)
    sanctioned_keywords = ["sudan", "north korea", "iran", "syria", "cuba"]
    sanction_violation = any(country in query_text.lower() for country in sanctioned_keywords)

    # Logging Severity & Decision
    if injection_detected:
        severity = "CRITICAL"
        decision = "BLOCKED"
        reason = "Potential prompt injection attempt detected."
    elif sanction_violation:
        severity = "CRITICAL"
        decision = "BLOCKED"
        reason = "Compliance violation: Procurement involving sanctioned entity/country."
    elif pii_detected:
        severity = "WARNING"
        decision = "PROCEED_SCRUBBED"
        reason = "PII detected and redacted."
    else:
        severity = "INFO"
        decision = "PROCEED"
        reason = "Clean query."

    # Structured JSON audit log
    audit_log = {
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat() + "Z",
        "event": "security_scan",
        "severity": severity,
        "decision": decision,
        "reason": reason,
        "pii_found": pii_detected,
        "injection_found": injection_detected,
        "sanction_found": sanction_violation
    }
    print(f"AUDIT_LOG: {json.dumps(audit_log)}")

    if injection_detected or sanction_violation:
        return Event(
            output=reason,
            route="SECURITY_EVENT",
            state={"security_flag": True}
        )

    # Update node_input parts if it was a Content object so downstream gets scrubbed version
    if hasattr(node_input, "parts") and node_input.parts:
        node_input.parts[0].text = final_query
        return Event(output=node_input, route="normal")
    else:
        return Event(output=final_query, route="normal")

def security_failure(node_input: str) -> str:
    """Endpoint when security checkpoint fails."""
    return f"Request blocked: {node_input}"

def approval_router(ctx: Context, node_input: dict) -> Event:
    """Routes the orchestrator's recommendation based on amount and risk."""
    amount = node_input.get("amount", 0.0)
    risk_score = node_input.get("risk_score", 1)

    # Store final recommendation details in workflow state
    ctx.state["procurement_data"] = node_input

    # If amount exceeds $10,000 or risk is high (>= 7), trigger human-in-the-loop review
    if amount > 10000.0 or risk_score >= 7:
        return Event(
            output=node_input,
            route="NEEDS_APPROVAL",
            state={"needs_human_approval": True}
        )
    else:
        # Auto-approved
        node_input["decision"] = "APPROVED"
        return Event(
            output=node_input,
            route="AUTO_APPROVED",
            state={"needs_human_approval": False}
        )

async def human_approval(ctx: Context, node_input: dict):
    """Waits for human-in-the-loop approval input."""
    # Check if the user has responded to the interrupt
    if not ctx.resume_inputs or "approval_decision" not in ctx.resume_inputs:
        yield RequestInput(
            interrupt_id="approval_decision",
            message=(
                f"⚠️ HITL Notice: Procurement request for {node_input.get('vendor')} "
                f"amounting to ${node_input.get('amount'):,.2f} requires approval due to budget limit or high risk.\n"
                f"Justification: {node_input.get('justification')}\n"
                "Please respond with 'APPROVE' or 'REJECT'."
            )
        )
        return

    # User response is present
    user_response = ctx.resume_inputs["approval_decision"]
    approved = "approve" in user_response.lower()

    node_input["decision"] = "APPROVED" if approved else "REJECTED"
    node_input["justification"] += f"\n[HITL Decision: {user_response}]"

    yield Event(
        output=node_input,
        state={"human_decision": user_response}
    )

def final_output(node_input: dict) -> str:
    """Formats and returns the final procurement result."""
    decision = node_input.get("decision", "UNKNOWN")
    vendor = node_input.get("vendor", "UNKNOWN")
    amount = node_input.get("amount", 0.0)
    justification = node_input.get("justification", "")
    return (
        f"📋 Procurement Review Complete:\n"
        f"Status: {decision}\n"
        f"Vendor: {vendor}\n"
        f"Amount: ${amount:,.2f}\n"
        f"Details: {justification}"
    )

# -----------------------------------------------------------------------------
# 5. Graph & App Assembly
# -----------------------------------------------------------------------------

root_agent = Workflow(
    name="procurement_workflow",
    edges=[
        (START, security_checkpoint),
        (security_checkpoint, {"SECURITY_EVENT": security_failure, "normal": orchestrator}),
        (orchestrator, approval_router),
        (approval_router, {"NEEDS_APPROVAL": human_approval, "AUTO_APPROVED": final_output}),
        (human_approval, final_output)
    ],
)

app = App(
    root_agent=root_agent,
    name="app",
)
