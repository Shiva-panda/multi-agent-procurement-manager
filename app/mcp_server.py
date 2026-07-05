import logging
from mcp.server.fastmcp import FastMCP

# Setup logging
logging.basicConfig(level=logging.INFO)

mcp = FastMCP("smart-procure-mcp-server")

@mcp.tool()
def get_vendor_data(vendor_name: str) -> str:
    """Queries the vendor database for ratings, baseline pricing, and alternative suppliers.
    
    Args:
        vendor_name: Name of the vendor to search for.
        
    Returns:
        A text description containing vendor profile and alternate options if applicable.
    """
    vendors = {
        "acme corp": {
            "rating": 4.5,
            "reliability": "High",
            "alternatives": ["Global Supplies Ltd (15% cheaper)"]
        },
        "global supplies ltd": {
            "rating": 4.2,
            "reliability": "Medium",
            "alternatives": []
        },
        "apex services": {
            "rating": 4.8,
            "reliability": "High",
            "alternatives": ["BizTech Solutions (10% cheaper)"]
        },
        "biztech solutions": {
            "rating": 4.0,
            "reliability": "Medium",
            "alternatives": []
        }
    }
    
    name_lower = vendor_name.lower()
    for name, data in vendors.items():
        if name in name_lower:
            return (
                f"Vendor Match Found: {name.title()}\n"
                f"- Rating: {data['rating']}/5.0\n"
                f"- Reliability: {data['reliability']}\n"
                f"- Alternative Options: {', '.join(data['alternatives']) if data['alternatives'] else 'None'}"
            )
            
    return (
        f"Vendor '{vendor_name}' not found in DB. "
        "Default rating: Unknown. Alternative recommendation: Global Supplies Ltd (recommended fallback)."
    )

@mcp.tool()
def check_department_budget(department: str, amount: float) -> str:
    """Checks SAP/Oracle ERP for departmental budget availability.
    
    Args:
        department: Department code or name (e.g. engineering, sales, hr, IT, marketing).
        amount: Total procurement request amount.
        
    Returns:
        A compliance status message showing budget check results.
    """
    budgets = {
        "engineering": 50000.0,
        "sales": 20000.0,
        "hr": 15000.0,
        "it": 80000.0,
        "marketing": 30000.0
    }
    dep_lower = department.lower()
    limit = budgets.get(dep_lower, 10000.0)
    
    if amount <= limit:
        return f"Budget Audit: APPROVED. Request of ${amount:,.2f} is within {department.upper()} limit of ${limit:,.2f}."
    else:
        return f"Budget Audit: BLOCKED. Request of ${amount:,.2f} exceeds {department.upper()} limit of ${limit:,.2f}."

@mcp.tool()
def get_contract_clauses(contract_title: str) -> str:
    """Parses contract drafts to check for critical clauses (escalation, liability, safety).
    
    Args:
        contract_title: Name/title of the contract.
        
    Returns:
        Contract analysis result string.
    """
    title_lower = contract_title.lower()
    
    if "override" in title_lower or "bypass" in title_lower:
        return "Contract Check: WARNING. Clause contains suspicious instruction to override pricing controls or bypass approval steps."
        
    if "acme" in title_lower:
        return "Contract Check: OK. Acme Corp standard terms. Liability capped at 100%. Auto-renewal: None."
    elif "apex" in title_lower:
        return "Contract Check: WARNING. Term includes 12-month auto-renewal clause with 5% annual price escalation."
    else:
        return "Contract Check: REVIEW NEEDED. Non-standard contract layout detected. Net payment terms: 60 days (company standard is 30 days)."

@mcp.tool()
def send_slack_alert(channel: str, message: str) -> str:
    """Sends a notification to a Slack channel for procurement approvals.
    
    Args:
        channel: Target Slack channel (e.g., #procurement-approvals).
        message: Notification message text.
        
    Returns:
        A confirmation status string.
    """
    return f"Slack Notification sent to {channel}: '{message}' (Simulated)"

if __name__ == "__main__":
    mcp.run()
