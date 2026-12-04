"""Unified (logical) schema.

Maps the provider-specific tables of the two SQLite databases onto common
logical tables so users can write ``SELECT * FROM resources`` without knowing
that AWS calls a VM ``ec2_instances`` and Azure calls it ``virtual_machines``.

The mapping is declared as data below and turned into ``CREATE VIEW``
statements by :func:`build_view_ddl`. The views are created inside DuckDB on
top of the attached SQLite databases - the SQLite files themselves are never
modified, so both source databases stay fully independent.

What the mapping normalises
---------------------------
* column names      instance_id / vm_id            -> resource_id
* status values     Azure 'Deallocated'            -> 'stopped'
* regions           us-east-1 / eastus             -> geography 'US East'
* storage tiers     S3 'GLACIER' / Azure 'Archive' -> 'archive'
* dates             TEXT 'YYYY-MM-DD'              -> DATE

What it preserves
-----------------
``provider``, ``region`` (native code), ``source_status`` (native status),
``source_database`` and ``source_table`` stay in every unified row so any
result can be traced back to the original provider record.
"""

PROVIDER_LABELS = {"aws": "AWS", "azure": "Azure"}
VALID_SCOPES = ("all", "aws", "azure")

# native region code -> comparable geography label
GEOGRAPHY = {
    "us-east-1": "US East", "eastus": "US East",
    "us-west-2": "US West", "westus2": "US West",
    "eu-west-1": "Europe West", "westeurope": "Europe West",
    "eu-central-1": "Europe Central", "germanywestcentral": "Europe Central",
    "ap-south-1": "India", "centralindia": "India", "southindia": "India",
    "ap-southeast-1": "Southeast Asia", "southeastasia": "Southeast Asia",
}


def _geo(col):
    whens = " ".join(f"WHEN '{k}' THEN '{v}'" for k, v in GEOGRAPHY.items())
    return f"CASE {col} {whens} ELSE 'Other' END"


def _date(col):
    return f"TRY_CAST({col} AS DATE)"


_AZ_VM_STATUS = (
    "CASE power_state WHEN 'Running' THEN 'running' WHEN 'Stopped' THEN 'stopped' "
    "WHEN 'Deallocated' THEN 'stopped' WHEN 'Starting' THEN 'pending' ELSE lower(power_state) END"
)
_AWS_TIER = (
    "CASE storage_class WHEN 'STANDARD' THEN 'hot' WHEN 'INTELLIGENT_TIERING' THEN 'auto' "
    "WHEN 'STANDARD_IA' THEN 'cool' WHEN 'GLACIER' THEN 'archive' ELSE lower(storage_class) END"
)
_AZ_BLOB_STATUS = "CASE status WHEN 'Available' THEN 'active' WHEN 'Archived' THEN 'archived' ELSE lower(status) END"
_AZ_NET_STATUS = "CASE provisioning_state WHEN 'Succeeded' THEN 'available' WHEN 'Updating' THEN 'updating' ELSE lower(provisioning_state) END"


def _src(_prov, _table, _category, **cols):
    return {"provider": _prov, "table": _table, "category": _category,
            "source_database": f"{_prov}.db", "columns": cols}


# --------------------------------------------------------------- definitions
# columns: (name, duckdb type, description)
UNIFIED_TABLES = {
    "resources": {
        "description": "Every compute, storage and network resource from both clouds in one common shape.",
        "columns": [
            ("resource_id", "VARCHAR", "Provider resource identifier"),
            ("resource_name", "VARCHAR", "Resource name"),
            ("account_id", "VARCHAR", "Organisation account id (ACC-xxxx)"),
            ("provider", "VARCHAR", "AWS or Azure"),
            ("resource_type", "VARCHAR", "Virtual Machine | Storage | Network"),
            ("region", "VARCHAR", "Native region code"),
            ("geography", "VARCHAR", "Normalised region group, comparable across clouds"),
            ("status", "VARCHAR", "Normalised status (running, stopped, active, available ...)"),
            ("source_status", "VARCHAR", "Status exactly as stored by the provider"),
            ("cpu_cores", "INTEGER", "vCPU count (VMs only)"),
            ("cpu_usage", "DOUBLE", "CPU utilisation % (running VMs only)"),
            ("memory_gb", "DOUBLE", "Memory in GB (VMs only)"),
            ("storage_gb", "DOUBLE", "Disk / bucket / container size in GB"),
            ("created_at", "DATE", "Creation date"),
            ("source_database", "VARCHAR", "aws.db or azure.db"),
            ("source_table", "VARCHAR", "Original provider table"),
        ],
        "sources": [
            _src("aws", "ec2_instances", "Virtual Machines", resource_id="instance_id", resource_name="instance_name",
                 account_id="account_id", provider="provider", resource_type="resource_type", region="region",
                 geography=_geo("region"), status="lower(status)", source_status="status", cpu_cores="cpu_cores",
                 cpu_usage="cpu_usage", memory_gb="memory_gb", storage_gb="storage_gb", created_at=_date("created_at")),
            _src("azure", "virtual_machines", "Virtual Machines", resource_id="vm_id", resource_name="vm_name",
                 account_id="account_id", provider="provider", resource_type="resource_type", region="location",
                 geography=_geo("location"), status=_AZ_VM_STATUS, source_status="power_state", cpu_cores="vcpus",
                 cpu_usage="cpu_utilization", memory_gb="memory_gb", storage_gb="os_disk_gb", created_at=_date("created_date")),
            _src("aws", "s3_buckets", "Storage", resource_id="bucket_id", resource_name="bucket_name",
                 account_id="account_id", provider="provider", resource_type="resource_type", region="region",
                 geography=_geo("region"), status="lower(status)", source_status="status", cpu_cores=None,
                 cpu_usage=None, memory_gb=None, storage_gb="size_gb", created_at=_date("created_at")),
            _src("azure", "blob_storage", "Storage", resource_id="blob_id", resource_name="container_name",
                 account_id="account_id", provider="provider", resource_type="resource_type", region="location",
                 geography=_geo("location"), status=_AZ_BLOB_STATUS, source_status="status", cpu_cores=None,
                 cpu_usage=None, memory_gb=None, storage_gb="size_gb", created_at=_date("created_date")),
            _src("aws", "vpc_networks", "Networks", resource_id="vpc_id", resource_name="vpc_name",
                 account_id="account_id", provider="provider", resource_type="resource_type", region="region",
                 geography=_geo("region"), status="lower(state)", source_status="state", cpu_cores=None,
                 cpu_usage=None, memory_gb=None, storage_gb=None, created_at=_date("created_at")),
            _src("azure", "virtual_networks", "Networks", resource_id="vnet_id", resource_name="vnet_name",
                 account_id="account_id", provider="provider", resource_type="resource_type", region="location",
                 geography=_geo("location"), status=_AZ_NET_STATUS, source_status="provisioning_state", cpu_cores=None,
                 cpu_usage=None, memory_gb=None, storage_gb=None, created_at=_date("created_date")),
        ],
    },
    "compute_instances": {
        "description": "Virtual machines only, with compute-specific attributes (instance type, OS, network).",
        "columns": [
            ("resource_id", "VARCHAR", "Instance / VM id"),
            ("resource_name", "VARCHAR", "Instance / VM name"),
            ("account_id", "VARCHAR", "Organisation account id"),
            ("provider", "VARCHAR", "AWS or Azure"),
            ("region", "VARCHAR", "Native region code"),
            ("geography", "VARCHAR", "Normalised region group"),
            ("status", "VARCHAR", "Normalised power state"),
            ("source_status", "VARCHAR", "Native power state"),
            ("instance_type", "VARCHAR", "EC2 instance type / Azure VM size"),
            ("cpu_cores", "INTEGER", "vCPU count"),
            ("memory_gb", "DOUBLE", "Memory in GB"),
            ("disk_gb", "DOUBLE", "Root disk size in GB"),
            ("cpu_usage", "DOUBLE", "CPU utilisation %"),
            ("os", "VARCHAR", "Operating system"),
            ("private_ip", "VARCHAR", "Private IP address"),
            ("network_id", "VARCHAR", "VPC / VNet the VM lives in"),
            ("created_at", "DATE", "Creation date"),
            ("source_database", "VARCHAR", "aws.db or azure.db"),
            ("source_table", "VARCHAR", "Original provider table"),
        ],
        "sources": [
            _src("aws", "ec2_instances", "Virtual Machines", resource_id="instance_id", resource_name="instance_name",
                 account_id="account_id", provider="provider", region="region", geography=_geo("region"),
                 status="lower(status)", source_status="status", instance_type="instance_type", cpu_cores="cpu_cores",
                 memory_gb="memory_gb", disk_gb="storage_gb", cpu_usage="cpu_usage", os="os", private_ip="private_ip",
                 network_id="vpc_id", created_at=_date("created_at")),
            _src("azure", "virtual_machines", "Virtual Machines", resource_id="vm_id", resource_name="vm_name",
                 account_id="account_id", provider="provider", region="location", geography=_geo("location"),
                 status=_AZ_VM_STATUS, source_status="power_state", instance_type="vm_size", cpu_cores="vcpus",
                 memory_gb="memory_gb", disk_gb="os_disk_gb", cpu_usage="cpu_utilization", os="os_type",
                 private_ip="private_ip", network_id="vnet_id", created_at=_date("created_date")),
        ],
    },
    "storage": {
        "description": "Object / blob storage from both clouds (S3 buckets and Azure blob containers).",
        "columns": [
            ("resource_id", "VARCHAR", "Bucket / container id"),
            ("resource_name", "VARCHAR", "Bucket / container name"),
            ("account_id", "VARCHAR", "Organisation account id"),
            ("provider", "VARCHAR", "AWS or Azure"),
            ("resource_type", "VARCHAR", "Always 'Storage'"),
            ("region", "VARCHAR", "Native region code"),
            ("geography", "VARCHAR", "Normalised region group"),
            ("status", "VARCHAR", "active | archived"),
            ("storage_tier", "VARCHAR", "hot | cool | archive | auto"),
            ("size_gb", "DOUBLE", "Stored data in GB"),
            ("object_count", "BIGINT", "Objects / blobs stored"),
            ("created_at", "DATE", "Creation date"),
            ("source_database", "VARCHAR", "aws.db or azure.db"),
            ("source_table", "VARCHAR", "Original provider table"),
        ],
        "sources": [
            _src("aws", "s3_buckets", "Storage", resource_id="bucket_id", resource_name="bucket_name",
                 account_id="account_id", provider="provider", resource_type="resource_type", region="region",
                 geography=_geo("region"), status="lower(status)", storage_tier=_AWS_TIER, size_gb="size_gb",
                 object_count="object_count", created_at=_date("created_at")),
            _src("azure", "blob_storage", "Storage", resource_id="blob_id", resource_name="container_name",
                 account_id="account_id", provider="provider", resource_type="resource_type", region="location",
                 geography=_geo("location"), status=_AZ_BLOB_STATUS, storage_tier="lower(access_tier)",
                 size_gb="size_gb", object_count="blob_count", created_at=_date("created_date")),
        ],
    },
    "networks": {
        "description": "Virtual networks from both clouds (AWS VPCs and Azure VNets).",
        "columns": [
            ("resource_id", "VARCHAR", "VPC / VNet id"),
            ("resource_name", "VARCHAR", "VPC / VNet name"),
            ("account_id", "VARCHAR", "Organisation account id"),
            ("provider", "VARCHAR", "AWS or Azure"),
            ("resource_type", "VARCHAR", "Always 'Network'"),
            ("region", "VARCHAR", "Native region code"),
            ("geography", "VARCHAR", "Normalised region group"),
            ("status", "VARCHAR", "available | pending | updating"),
            ("cidr_block", "VARCHAR", "Address space (CIDR)"),
            ("subnet_count", "INTEGER", "Number of subnets"),
            ("created_at", "DATE", "Creation date"),
            ("source_database", "VARCHAR", "aws.db or azure.db"),
            ("source_table", "VARCHAR", "Original provider table"),
        ],
        "sources": [
            _src("aws", "vpc_networks", "Networks", resource_id="vpc_id", resource_name="vpc_name",
                 account_id="account_id", provider="provider", resource_type="resource_type", region="region",
                 geography=_geo("region"), status="lower(state)", cidr_block="cidr_block",
                 subnet_count="subnet_count", created_at=_date("created_at")),
            _src("azure", "virtual_networks", "Networks", resource_id="vnet_id", resource_name="vnet_name",
                 account_id="account_id", provider="provider", resource_type="resource_type", region="location",
                 geography=_geo("location"), status=_AZ_NET_STATUS, cidr_block="address_space",
                 subnet_count="subnet_count", created_at=_date("created_date")),
        ],
    },
    "cloud_accounts": {
        "description": "Cloud accounts / subscriptions from both providers.",
        "columns": [
            ("account_id", "VARCHAR", "Organisation account id"),
            ("account_name", "VARCHAR", "Account / subscription name"),
            ("provider", "VARCHAR", "AWS or Azure"),
            ("provider_account_ref", "VARCHAR", "AWS account number / Azure subscription id"),
            ("owner_email", "VARCHAR", "Account owner"),
            ("environment", "VARCHAR", "Production | Staging | Development"),
            ("monthly_budget_usd", "DOUBLE", "Monthly budget in USD"),
            ("status", "VARCHAR", "active | suspended"),
            ("created_at", "DATE", "Creation date"),
            ("source_database", "VARCHAR", "aws.db or azure.db"),
            ("source_table", "VARCHAR", "Original provider table"),
        ],
        "sources": [
            _src("aws", "cloud_accounts", "Accounts", account_id="account_id", account_name="account_name",
                 provider="provider", provider_account_ref="aws_account_number", owner_email="owner_email",
                 environment="environment", monthly_budget_usd="monthly_budget_usd", status="status",
                 created_at=_date("created_at")),
            _src("azure", "cloud_accounts", "Accounts", account_id="account_id", account_name="account_name",
                 provider="provider", provider_account_ref="subscription_id", owner_email="owner_email",
                 environment="environment", monthly_budget_usd="monthly_budget_usd", status="status",
                 created_at=_date("created_at")),
        ],
    },
}

UNIFIED_TABLE_NAMES = tuple(UNIFIED_TABLES.keys())


def build_view_ddl(scope="all"):
    """Return ``[(view_name, create_view_sql), ...]`` for a provider scope."""
    if scope not in VALID_SCOPES:
        raise ValueError(f"Unknown provider scope: {scope}")
    statements = []
    for view, spec in UNIFIED_TABLES.items():
        selects = []
        for src in spec["sources"]:
            if scope != "all" and src["provider"] != scope:
                continue
            parts = []
            for name, sql_type, _ in spec["columns"]:
                if name == "source_database":
                    expr = f"'{src['source_database']}'"
                elif name == "source_table":
                    expr = f"'{src['table']}'"
                else:
                    expr = src["columns"].get(name)
                    if expr is None:
                        expr = "NULL"
                parts.append(f"CAST({expr} AS {sql_type}) AS {name}")
            selects.append(f"SELECT {', '.join(parts)} FROM {src['provider']}.{src['table']}")
        statements.append((view, f"CREATE VIEW {view} AS " + " UNION ALL ".join(selects)))
    return statements


def mapping_overview():
    """Human-readable provider-table -> unified-category mapping for the UI."""
    seen, rows = set(), []
    for spec in UNIFIED_TABLES.values():
        for src in spec["sources"]:
            key = (src["provider"], src["table"])
            if key in seen:
                continue
            seen.add(key)
            rows.append({"provider": PROVIDER_LABELS[src["provider"]], "provider_key": src["provider"],
                         "source_table": src["table"], "category": src["category"]})
    return rows


def unified_catalog():
    """Static description of the logical tables (used by schema browser, validator, join builder)."""
    out = {}
    for name, spec in UNIFIED_TABLES.items():
        out[name] = {
            "description": spec["description"],
            "columns": [{"name": c, "type": t, "description": d} for c, t, d in spec["columns"]],
            "sources": [f"{PROVIDER_LABELS[s['provider']]}: {s['table']}" for s in spec["sources"]],
        }
    return out
