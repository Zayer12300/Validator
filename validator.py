import os
import httpx
import json
from datetime import datetime
from typing import List, Dict, Any, Optional

# --- Configuration ---
SAP_BASE_URL = os.getenv("SAP_BASE_URL")
SAP_USER = os.getenv("SAP_USER")
SAP_PASSWORD = os.getenv("SAP_PASSWORD")
OIC_BASE_URL = os.getenv("OIC_BASE_URL")
OIC_USER = os.getenv("OIC_USER")
OIC_PASSWORD = os.getenv("OIC_PASSWORD")
MOCK_DATA_MODE = os.getenv("MOCK_DATA_MODE", "true").lower() == "true"

async def get_sap_data(entity: str, po_number: str) -> List[Dict[str, Any]]:
    if MOCK_DATA_MODE:
        return [] # Mocking empty for now, or could return realistic mocks

    url = f"{SAP_BASE_URL}/{entity}?$filter=PurchaseOrder eq '{po_number}'&$format=json"
    
    async with httpx.AsyncClient(verify=False) as client:
        try:
            response = await client.get(url, auth=(SAP_USER, SAP_PASSWORD), timeout=30)
            if response.status_code == 200:
                data = response.json()
                if "d" in data:
                    d = data["d"]
                    if isinstance(d, dict) and "results" in d:
                        return d["results"]
                    return [d] if isinstance(d, dict) else []
                return data.get("value", [])
            return []
        except Exception as e:
            print(f"SAP Error: {e}")
            return []

async def track_oic_instance(po_number: str) -> Dict[str, Any]:
    if MOCK_DATA_MODE:
        # Realistic mock for OIC tracking
        return {
            "status": "COMPLETED",
            "instanceId": "OIC-1029384756",
            "startTime": datetime.now().isoformat(),
            "integrationName": "Aramco_to_ASMO_PO_Sync",
            "details": "Message successfully delivered to S/4HANA OData service.",
            "activityStream": [
                {"timestamp": "2026-05-01T10:00:00Z", "message": "Received PR from Aramco Gateway"},
                {"timestamp": "2026-05-01T10:00:05Z", "message": "Transformation applied successfully"},
                {"timestamp": "2026-05-01T10:00:10Z", "message": "Sent to ASMO S/4HANA (PurchaseOrderService)"},
                {"timestamp": "2026-05-01T10:00:12Z", "message": "Received Success Response (201 Created)"}
            ]
        }

    if not OIC_BASE_URL:
        return {"status": "NOT_CONFIGURED", "details": "OIC credentials missing in .env"}

    url = f"{OIC_BASE_URL}/ic/api/integration/v1/monitoring/instances?timewindow=1d&$filter=trackingVariable1 eq '{po_number}'"
    
    async with httpx.AsyncClient() as client:
        try:
            response = await client.get(url, auth=(OIC_USER, OIC_PASSWORD), timeout=30)
            if response.status_code == 200:
                instances = response.json().get("items", [])
                if not instances:
                    return {"status": "NOT_FOUND", "details": f"No OIC instance found for PO {po_number}"}
                
                instance = instances[0]
                instance_id = instance["id"]
                
                # Fetch activity stream
                stream_url = f"{OIC_BASE_URL}/ic/api/integration/v1/monitoring/instances/{instance_id}/activityStream"
                stream_res = await client.get(stream_url, auth=(OIC_USER, OIC_PASSWORD))
                stream = stream_res.json().get("items", []) if stream_res.status_code == 200 else []
                
                return {
                    "status": instance.get("status"),
                    "instanceId": instance_id,
                    "startTime": instance.get("startTime"),
                    "integrationName": instance.get("integrationName"),
                    "details": "Retrieved from OIC Monitoring API",
                    "activityStream": [{"timestamp": s.get("timestamp"), "message": s.get("message")} for s in stream]
                }
            return {"status": "ERROR", "details": f"OIC API returned {response.status_code}"}
        except Exception as e:
            return {"status": "ERROR", "details": str(e)}

async def diagnose_po_full(po_number: str) -> Dict[str, Any]:
    # 1. Fetch SAP Data
    items = await get_sap_data("I_PurchaseOrderItem", po_number)
    schedules = await get_sap_data("I_PurchaseOrderScheduleLine", po_number)
    
    # 2. Fetch OIC Data
    oic_status = await track_oic_instance(po_number)
    
    # 3. Analyze Findings
    findings = []
    severity = "LOW"
    
    if not items:
        if oic_status["status"] == "FAILED":
            findings.append(f"PO missing in SAP because OIC integration failed: {oic_status['details']}")
            severity = "HIGH"
        elif oic_status["status"] == "COMPLETED":
            findings.append("OIC reports success but PO not found in SAP. Check background job/inbound processing.")
            severity = "HIGH"
        else:
            findings.append("PO not found in SAP and no recent OIC activity detected.")
            severity = "MEDIUM"
    else:
        # Add logic similar to P2PValidator.py
        for item in items:
            if not item.get("StorageLocation"):
                findings.append(f"Item {item.get('PurchaseOrderItem')}: Missing Storage Location")
                severity = "HIGH"
    
    return {
        "po_number": po_number,
        "sap_status": "FOUND" if items else "NOT_FOUND",
        "oic_status": oic_status,
        "findings": findings,
        "severity": severity,
        "timestamp": datetime.now().isoformat()
    }
