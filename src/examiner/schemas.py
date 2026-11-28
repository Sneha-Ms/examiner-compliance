"""Source dataset definitions: one place for columns, keys and validation rules.

The data generator, the Bronze loader and the Silver transforms all read this file,
so column order and names cannot drift between them.

For each dataset:
- folder:        sub-folder of the landing Volume
- file_format:   csv or json
- source_system: value for the Bronze `source_system` column
                 (None = the file has its own source_system column)
- columns:       business columns in file order (all read as STRING in Bronze)
- business_key:  Silver de-duplication key (latest version wins)
- required:      columns that must not be empty, or the row goes to quarantine
- typed:         columns that must parse as this Spark type, or the row goes to quarantine
"""

from __future__ import annotations

DATASETS: dict[str, dict] = {
    "customer_account": {
        "folder": "customer_account",
        "file_format": "csv",
        "source_system": "CORE_BANKING",
        "columns": [
            "customer_id", "account_id", "customer_name", "date_of_birth", "email",
            "risk_rating", "country_code", "account_status", "account_open_date",
            "account_close_date", "product_type", "last_customer_activity_date",
        ],
        "business_key": ["account_id"],
        "required": ["customer_id", "account_id"],
        "typed": {
            "date_of_birth": "DATE",
            "account_open_date": "DATE",
            "account_close_date": "DATE",
            "last_customer_activity_date": "DATE",
        },
    },
    "transaction": {
        "folder": "transaction",
        "file_format": "json",
        "source_system": None,  # each JSON row says CORE_BANKING, SWIFT or CARDS
        "columns": [
            "transaction_id", "customer_id", "account_id", "transaction_timestamp",
            "transaction_type", "amount", "currency_code", "country_code", "channel",
            "status", "source_system", "approval_id", "approver_employee_id", "evidence_id",
        ],
        "business_key": ["transaction_id"],
        "required": ["transaction_id", "account_id", "amount", "transaction_timestamp"],
        "typed": {
            "transaction_timestamp": "TIMESTAMP",
            "amount": "DECIMAL(18,2)",
        },
    },
    "employee_access": {
        "folder": "employee_access",
        "file_format": "csv",
        "source_system": "IAM",  # IAM extract, enriched with HR termination dates
        "columns": [
            "access_record_id", "employee_id", "employee_name", "employee_role",
            "business_unit", "access_role", "application_name", "access_status",
            "access_granted_date", "access_review_date", "termination_date",
            "privileged_access_flag", "manager_id",
        ],
        "business_key": ["access_record_id"],
        "required": ["access_record_id", "employee_id", "application_name"],
        "typed": {
            "access_granted_date": "DATE",
            "access_review_date": "DATE",
            "termination_date": "DATE",
        },
    },
    "regulatory_reporting": {
        "folder": "regulatory_reporting",
        "file_format": "csv",
        "source_system": "REG_REPORTING",
        "columns": [
            "report_id", "report_type", "reporting_period", "related_transaction_id",
            "reported_amount", "submission_status", "submission_timestamp",
            "approval_status",
        ],
        "business_key": ["report_id"],
        "required": ["report_id", "report_type", "reporting_period"],
        "typed": {
            "reported_amount": "DECIMAL(18,2)",
            "submission_timestamp": "TIMESTAMP",
        },
    },
    "control_catalogue": {
        "folder": "control_catalogue",
        "file_format": "csv",
        "source_system": "GRC",
        "columns": [
            "control_id", "control_name", "control_domain", "severity", "test_type",
            "threshold", "frequency", "control_owner", "policy_reference",
            "remediation_action", "active_flag",
        ],
        "business_key": ["control_id"],
        "required": ["control_id", "threshold", "active_flag"],
        "typed": {"threshold": "DECIMAL(9,4)"},
    },
    "compliance_issues": {
        "folder": "compliance_issues",
        "file_format": "csv",
        "source_system": "GRC",
        "columns": [
            "issue_id", "control_id", "exception_id", "issue_title", "issue_owner",
            "business_unit", "severity", "issue_status", "opened_date",
            "target_remediation_date", "actual_remediation_date", "validation_status",
            "closed_by",
        ],
        "business_key": ["issue_id"],
        "required": ["issue_id", "control_id"],
        "typed": {
            "opened_date": "DATE",
            "target_remediation_date": "DATE",
            "actual_remediation_date": "DATE",
        },
    },
}

# Datasets loaded with a plain batch read (transactions use Auto Loader instead).
BATCH_DATASETS = [
    "customer_account", "employee_access", "regulatory_reporting",
    "control_catalogue", "compliance_issues",
]

# Bronze metadata columns added to every Bronze row.
BRONZE_METADATA = [
    "_rescued_data", "ingestion_timestamp", "batch_id", "source_file",
    "source_system", "record_hash",
]
