"""Database initialisation for the Unified SQL Interface prototype.

Creates three local SQLite files:

* ``aws.db``     - simulated AWS infrastructure inventory
* ``azure.db``   - simulated Microsoft Azure infrastructure inventory
* ``history.db`` - persistent query history

A database is created and seeded **only if its file does not exist yet**, so
restarting the server never overwrites data a user has already changed.
Run ``python database/initialize.py --reset`` to rebuild the sample data on
purpose.

NOTE: the data is synthetic (generated with a fixed random seed so every
installation gets identical rows). Nothing here talks to a real cloud account.
"""
import argparse
import os
import random
import sqlite3
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from config import Config  # noqa: E402

SEED = 20260101

# --------------------------------------------------------------------------
# Business units. account_id is an organisation-level key (ACC-xxxx) used by
# BOTH clouds, which is what makes cross-database joins meaningful: a business
# unit can run workloads on AWS, Azure or both.
# --------------------------------------------------------------------------
BUSINESS_UNITS = {
    "ACC-1001": ("Retail Platform", "retail.platform@acmecloud.example", "Production"),
    "ACC-1002": ("Payments Engine", "payments@acmecloud.example", "Production"),
    "ACC-1003": ("Data Analytics", "analytics@acmecloud.example", "Production"),
    "ACC-1004": ("Customer Portal", "portal@acmecloud.example", "Production"),
    "ACC-1005": ("DevOps Tooling", "devops@acmecloud.example", "Development"),
    "ACC-1006": ("ML Research", "ml.research@acmecloud.example", "Staging"),
    "ACC-1007": ("Internal IT", "it.ops@acmecloud.example", "Production"),
    "ACC-1008": ("Partner Integrations", "partners@acmecloud.example", "Staging"),
}
AWS_ACCOUNTS = ["ACC-1001", "ACC-1002", "ACC-1003", "ACC-1004", "ACC-1005", "ACC-1006"]
AZURE_ACCOUNTS = ["ACC-1003", "ACC-1004", "ACC-1005", "ACC-1006", "ACC-1007", "ACC-1008"]

AWS_VPCS = [  # (account, region, cidr, subnets)
    ("ACC-1001", "us-east-1", "10.10.0.0/16", 6),
    ("ACC-1001", "eu-west-1", "10.11.0.0/16", 4),
    ("ACC-1002", "us-east-1", "10.20.0.0/16", 6),
    ("ACC-1003", "ap-south-1", "10.30.0.0/16", 4),
    ("ACC-1003", "us-west-2", "10.31.0.0/16", 3),
    ("ACC-1004", "eu-central-1", "10.40.0.0/16", 4),
    ("ACC-1005", "us-east-1", "10.50.0.0/16", 2),
    ("ACC-1006", "ap-southeast-1", "10.60.0.0/16", 3),
]
AZURE_VNETS = [
    ("ACC-1003", "centralindia", "172.16.0.0/16", 4),
    ("ACC-1004", "westeurope", "172.17.0.0/16", 5),
    ("ACC-1005", "eastus", "172.18.0.0/16", 3),
    ("ACC-1005", "westus2", "172.19.0.0/16", 2),
    ("ACC-1006", "southeastasia", "172.20.0.0/16", 3),
    ("ACC-1006", "germanywestcentral", "172.21.0.0/16", 3),
    ("ACC-1007", "eastus", "172.22.0.0/16", 4),
    ("ACC-1008", "southindia", "172.23.0.0/16", 2),
]

EC2_TYPES = [  # (type, vCPU, memGB)
    ("t3.micro", 2, 1), ("t3.small", 2, 2), ("t3.medium", 2, 4), ("t3.large", 2, 8),
    ("m5.large", 2, 8), ("m5.xlarge", 4, 16), ("m5.2xlarge", 8, 32),
    ("c5.xlarge", 4, 8), ("c5.2xlarge", 8, 16), ("r5.large", 2, 16), ("r5.xlarge", 4, 32),
]
AZURE_SIZES = [
    ("Standard_B1s", 1, 1), ("Standard_B2s", 2, 4), ("Standard_D2s_v3", 2, 8),
    ("Standard_D4s_v3", 4, 16), ("Standard_D8s_v3", 8, 32), ("Standard_E2s_v3", 2, 16),
    ("Standard_E4s_v3", 4, 32), ("Standard_F4s_v2", 4, 8), ("Standard_F8s_v2", 8, 16),
]
ROLES = ["web", "api", "db", "cache", "worker", "batch", "auth", "gateway",
         "monitor", "etl", "ml-train", "bastion", "search", "queue"]
ENV_SUFFIX = {"Production": "prod", "Development": "dev", "Staging": "stg"}


# ------------------------------------------------------------------ schema
AWS_SCHEMA = """
CREATE TABLE IF NOT EXISTS cloud_accounts (
    account_id          TEXT PRIMARY KEY,
    account_name        TEXT NOT NULL,
    provider            TEXT NOT NULL DEFAULT 'AWS',
    aws_account_number  TEXT NOT NULL UNIQUE,
    owner_email         TEXT NOT NULL,
    environment         TEXT NOT NULL CHECK (environment IN ('Production','Staging','Development')),
    monthly_budget_usd  REAL NOT NULL,
    status              TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','suspended')),
    created_at          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS vpc_networks (
    vpc_id        TEXT PRIMARY KEY,
    vpc_name      TEXT NOT NULL,
    account_id    TEXT NOT NULL REFERENCES cloud_accounts(account_id),
    provider      TEXT NOT NULL DEFAULT 'AWS',
    resource_type TEXT NOT NULL DEFAULT 'Network',
    region        TEXT NOT NULL,
    cidr_block    TEXT NOT NULL,
    subnet_count  INTEGER NOT NULL DEFAULT 0,
    state         TEXT NOT NULL CHECK (state IN ('available','pending')),
    is_default    INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ec2_instances (
    instance_id       TEXT PRIMARY KEY,
    instance_name     TEXT NOT NULL,
    account_id        TEXT NOT NULL REFERENCES cloud_accounts(account_id),
    provider          TEXT NOT NULL DEFAULT 'AWS',
    resource_type     TEXT NOT NULL DEFAULT 'Virtual Machine',
    instance_type     TEXT NOT NULL,
    region            TEXT NOT NULL,
    availability_zone TEXT NOT NULL,
    status            TEXT NOT NULL CHECK (status IN ('running','stopped','pending','terminated')),
    cpu_cores         INTEGER NOT NULL,
    memory_gb         REAL NOT NULL,
    storage_gb        INTEGER NOT NULL,
    cpu_usage         REAL,
    os                TEXT NOT NULL,
    private_ip        TEXT,
    vpc_id            TEXT REFERENCES vpc_networks(vpc_id),
    created_at        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS s3_buckets (
    bucket_id          TEXT PRIMARY KEY,
    bucket_name        TEXT NOT NULL UNIQUE,
    account_id         TEXT NOT NULL REFERENCES cloud_accounts(account_id),
    provider           TEXT NOT NULL DEFAULT 'AWS',
    resource_type      TEXT NOT NULL DEFAULT 'Storage',
    region             TEXT NOT NULL,
    status             TEXT NOT NULL CHECK (status IN ('active','archived')),
    storage_class      TEXT NOT NULL,
    versioning_enabled INTEGER NOT NULL DEFAULT 0,
    size_gb            REAL NOT NULL,
    object_count       INTEGER NOT NULL,
    created_at         TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ec2_account ON ec2_instances(account_id);
CREATE INDEX IF NOT EXISTS idx_ec2_region  ON ec2_instances(region);
CREATE INDEX IF NOT EXISTS idx_ec2_status  ON ec2_instances(status);
CREATE INDEX IF NOT EXISTS idx_ec2_vpc     ON ec2_instances(vpc_id);
CREATE INDEX IF NOT EXISTS idx_s3_account  ON s3_buckets(account_id);
CREATE INDEX IF NOT EXISTS idx_s3_region   ON s3_buckets(region);
CREATE INDEX IF NOT EXISTS idx_vpc_account ON vpc_networks(account_id);
CREATE INDEX IF NOT EXISTS idx_vpc_region  ON vpc_networks(region);
"""

AZURE_SCHEMA = """
CREATE TABLE IF NOT EXISTS cloud_accounts (
    account_id      TEXT PRIMARY KEY,
    account_name    TEXT NOT NULL,
    provider        TEXT NOT NULL DEFAULT 'Azure',
    subscription_id TEXT NOT NULL UNIQUE,
    owner_email     TEXT NOT NULL,
    environment     TEXT NOT NULL CHECK (environment IN ('Production','Staging','Development')),
    monthly_budget_usd REAL NOT NULL,
    status          TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','suspended')),
    created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS virtual_networks (
    vnet_id            TEXT PRIMARY KEY,
    vnet_name          TEXT NOT NULL,
    account_id         TEXT NOT NULL REFERENCES cloud_accounts(account_id),
    provider           TEXT NOT NULL DEFAULT 'Azure',
    resource_type      TEXT NOT NULL DEFAULT 'Network',
    location           TEXT NOT NULL,
    address_space      TEXT NOT NULL,
    subnet_count       INTEGER NOT NULL DEFAULT 0,
    provisioning_state TEXT NOT NULL CHECK (provisioning_state IN ('Succeeded','Updating')),
    created_date       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS virtual_machines (
    vm_id           TEXT PRIMARY KEY,
    vm_name         TEXT NOT NULL,
    account_id      TEXT NOT NULL REFERENCES cloud_accounts(account_id),
    provider        TEXT NOT NULL DEFAULT 'Azure',
    resource_type   TEXT NOT NULL DEFAULT 'Virtual Machine',
    vm_size         TEXT NOT NULL,
    location        TEXT NOT NULL,
    resource_group  TEXT NOT NULL,
    power_state     TEXT NOT NULL CHECK (power_state IN ('Running','Stopped','Deallocated','Starting')),
    vcpus           INTEGER NOT NULL,
    memory_gb       REAL NOT NULL,
    os_disk_gb      INTEGER NOT NULL,
    cpu_utilization REAL,
    os_type         TEXT NOT NULL,
    private_ip      TEXT,
    vnet_id         TEXT REFERENCES virtual_networks(vnet_id),
    created_date    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS blob_storage (
    blob_id        TEXT PRIMARY KEY,
    container_name TEXT NOT NULL,
    storage_account TEXT NOT NULL,
    account_id     TEXT NOT NULL REFERENCES cloud_accounts(account_id),
    provider       TEXT NOT NULL DEFAULT 'Azure',
    resource_type  TEXT NOT NULL DEFAULT 'Storage',
    location       TEXT NOT NULL,
    status         TEXT NOT NULL CHECK (status IN ('Available','Archived')),
    access_tier    TEXT NOT NULL CHECK (access_tier IN ('Hot','Cool','Archive')),
    replication    TEXT NOT NULL,
    size_gb        REAL NOT NULL,
    blob_count     INTEGER NOT NULL,
    created_date   TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_vm_account  ON virtual_machines(account_id);
CREATE INDEX IF NOT EXISTS idx_vm_location ON virtual_machines(location);
CREATE INDEX IF NOT EXISTS idx_vm_state    ON virtual_machines(power_state);
CREATE INDEX IF NOT EXISTS idx_vm_vnet     ON virtual_machines(vnet_id);
CREATE INDEX IF NOT EXISTS idx_blob_account  ON blob_storage(account_id);
CREATE INDEX IF NOT EXISTS idx_blob_location ON blob_storage(location);
CREATE INDEX IF NOT EXISTS idx_vnet_account  ON virtual_networks(account_id);
CREATE INDEX IF NOT EXISTS idx_vnet_location ON virtual_networks(location);
"""

HISTORY_SCHEMA = """
CREATE TABLE IF NOT EXISTS query_history (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    sql_text       TEXT NOT NULL,
    provider_scope TEXT NOT NULL DEFAULT 'all',
    executed_at    TEXT NOT NULL,
    duration_ms    REAL,
    row_count      INTEGER,
    status         TEXT NOT NULL CHECK (status IN ('success','failed')),
    query_type     TEXT,
    error_code     TEXT,
    error_message  TEXT,
    source         TEXT NOT NULL DEFAULT 'editor'
);
CREATE INDEX IF NOT EXISTS idx_history_time   ON query_history(executed_at DESC);
CREATE INDEX IF NOT EXISTS idx_history_status ON query_history(status);
"""


# ------------------------------------------------------------------ helpers
def _rand_date(rng, start, end):
    start_d = date.fromisoformat(start) if isinstance(start, str) else start
    end_d = date.fromisoformat(end) if isinstance(end, str) else end
    span = max((end_d - start_d).days, 0)
    return (start_d + timedelta(days=rng.randint(0, span))).isoformat()


def _hex(rng, n):
    return "".join(rng.choice("0123456789abcdef") for _ in range(n))


def _az_suffix(region):
    return {"us-east-1": "a", "us-west-2": "b", "eu-west-1": "a", "eu-central-1": "b",
            "ap-south-1": "a", "ap-southeast-1": "b"}.get(region, "a")


def _vm_status_mix(rng):
    r = rng.random()
    if r < 0.62:
        return "running"
    if r < 0.88:
        return "stopped"
    if r < 0.94:
        return "pending"
    return "terminated"


# ------------------------------------------------------------------ seeding
def seed_aws(conn):
    rng = random.Random(SEED)
    c = conn.cursor()

    for acc in AWS_ACCOUNTS:
        name, email, env = BUSINESS_UNITS[acc]
        c.execute(
            "INSERT INTO cloud_accounts VALUES (?,?,?,?,?,?,?,?,?)",
            (acc, f"{name} (AWS)", "AWS", "".join(str(rng.randint(0, 9)) for _ in range(12)),
             email, env, float(rng.choice([2500, 4800, 7200, 12500, 18000, 26500])),
             "active", _rand_date(rng, "2019-03-01", "2021-12-31")),
        )

    vpcs = []
    for i, (acc, region, cidr, subnets) in enumerate(AWS_VPCS, start=1):
        vid = f"vpc-{_hex(rng, 8)}"
        env = ENV_SUFFIX[BUSINESS_UNITS[acc][2]]
        created = _rand_date(rng, "2021-06-01", "2022-06-30")
        c.execute(
            "INSERT INTO vpc_networks VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (vid, f"{BUSINESS_UNITS[acc][0].lower().replace(' ', '-')}-{env}-vpc", acc, "AWS",
             "Network", region, cidr, subnets, "available", 1 if i == 1 else 0, created),
        )
        vpcs.append((vid, acc, region, created))

    used_names = set()
    for n in range(1, 47):
        vid, acc, region, vpc_created = rng.choice(vpcs)
        env = ENV_SUFFIX[BUSINESS_UNITS[acc][2]]
        role = rng.choice(ROLES)
        name = f"{role}-{env}-{n:02d}"
        while name in used_names:
            name += "x"
        used_names.add(name)
        itype, cpu, mem = rng.choice(EC2_TYPES)
        status = _vm_status_mix(rng)
        usage = None
        if status == "running":
            usage = round(rng.choice([rng.uniform(4, 45), rng.uniform(30, 70), rng.uniform(72, 97)]), 1)
        c.execute(
            "INSERT INTO ec2_instances VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (f"i-{_hex(rng, 17)}", name, acc, "AWS", "Virtual Machine", itype, region,
             f"{region}{_az_suffix(region)}", status, cpu, float(mem),
             rng.choice([20, 30, 50, 80, 100, 200, 500]), usage,
             rng.choice(["Amazon Linux 2023", "Ubuntu 22.04", "Ubuntu 24.04", "Windows Server 2022", "RHEL 9"]),
             f"{rng.choice([10])}.{rng.randint(10, 60)}.{rng.randint(0, 5)}.{rng.randint(4, 250)}",
             vid, _rand_date(rng, vpc_created, "2026-10-31")),
        )

    buckets = [
        ("assets", "STANDARD"), ("logs", "STANDARD_IA"), ("backups", "GLACIER"), ("uploads", "STANDARD"),
        ("datalake", "INTELLIGENT_TIERING"), ("reports", "STANDARD_IA"), ("artifacts", "STANDARD"),
        ("archive", "GLACIER"), ("models", "STANDARD"), ("exports", "STANDARD_IA"),
        ("static-web", "STANDARD"), ("audit-trail", "GLACIER"), ("staging-data", "INTELLIGENT_TIERING"),
        ("media", "STANDARD"), ("ingest", "STANDARD"), ("snapshots", "GLACIER"),
    ]
    for n, (purpose, sclass) in enumerate(buckets, start=1):
        _, acc, region, _ = rng.choice(vpcs)
        env = ENV_SUFFIX[BUSINESS_UNITS[acc][2]]
        slug = BUSINESS_UNITS[acc][0].lower().replace(" ", "-")
        size = round(rng.uniform(5, 4000) if sclass != "STANDARD" else rng.uniform(1, 900), 1)
        c.execute(
            "INSERT INTO s3_buckets VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (f"s3-{n:04d}", f"acme-{slug}-{env}-{purpose}", acc, "AWS", "Storage", region,
             "archived" if sclass == "GLACIER" and rng.random() < 0.6 else "active", sclass,
             rng.choice([0, 1, 1]), size, int(size * rng.uniform(800, 9000)),
             _rand_date(rng, "2021-08-01", "2026-09-30")),
        )
    conn.commit()


def seed_azure(conn):
    rng = random.Random(SEED + 1)
    c = conn.cursor()

    for acc in AZURE_ACCOUNTS:
        name, email, env = BUSINESS_UNITS[acc]
        sub = "-".join(_hex(rng, n) for n in (8, 4, 4, 4, 12))
        c.execute(
            "INSERT INTO cloud_accounts VALUES (?,?,?,?,?,?,?,?,?)",
            (acc, f"{name} (Azure)", "Azure", sub, email, env,
             float(rng.choice([1800, 3500, 6000, 9500, 15000, 22000])),
             "suspended" if acc == "ACC-1008" else "active", _rand_date(rng, "2019-06-01", "2022-03-31")),
        )

    vnets = []
    for acc, loc, cidr, subnets in AZURE_VNETS:
        vid = f"vnet-{_hex(rng, 8)}"
        env = ENV_SUFFIX[BUSINESS_UNITS[acc][2]]
        created = _rand_date(rng, "2021-09-01", "2022-09-30")
        c.execute(
            "INSERT INTO virtual_networks VALUES (?,?,?,?,?,?,?,?,?,?)",
            (vid, f"vnet-{BUSINESS_UNITS[acc][0].lower().replace(' ', '-')}-{env}-{loc}", acc, "Azure",
             "Network", loc, cidr, subnets, "Updating" if loc == "southindia" else "Succeeded", created),
        )
        vnets.append((vid, acc, loc, created))

    used = set()
    for n in range(1, 41):
        vid, acc, loc, vnet_created = rng.choice(vnets)
        env = ENV_SUFFIX[BUSINESS_UNITS[acc][2]]
        role = rng.choice(ROLES)
        name = f"vm-{role}-{env}-{n:02d}"
        while name in used:
            name += "x"
        used.add(name)
        size, cpu, mem = rng.choice(AZURE_SIZES)
        r = rng.random()
        state = "Running" if r < 0.60 else "Deallocated" if r < 0.82 else "Stopped" if r < 0.94 else "Starting"
        usage = None
        if state == "Running":
            usage = round(rng.choice([rng.uniform(3, 40), rng.uniform(35, 70), rng.uniform(71, 96)]), 1)
        c.execute(
            "INSERT INTO virtual_machines VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (f"vm-{_hex(rng, 12)}", name, acc, "Azure", "Virtual Machine", size, loc,
             f"rg-{BUSINESS_UNITS[acc][0].lower().replace(' ', '-')}-{env}", state, cpu, float(mem),
             rng.choice([30, 64, 128, 256, 512]), usage,
             rng.choice(["Linux", "Linux", "Windows"]),
             f"172.{rng.randint(16, 23)}.{rng.randint(0, 5)}.{rng.randint(4, 250)}",
             vid, _rand_date(rng, vnet_created, "2026-10-31")),
        )

    containers = [
        ("media-assets", "Hot", "LRS"), ("app-logs", "Cool", "LRS"), ("cold-backups", "Archive", "GRS"),
        ("user-uploads", "Hot", "ZRS"), ("analytics-raw", "Hot", "GRS"), ("compliance-docs", "Archive", "GRS"),
        ("tmp-staging", "Cool", "LRS"), ("ml-datasets", "Hot", "LRS"), ("db-dumps", "Cool", "GRS"),
        ("reports-out", "Cool", "ZRS"), ("static-site", "Hot", "ZRS"), ("telemetry", "Hot", "LRS"),
        ("legacy-archive", "Archive", "LRS"), ("partner-drop", "Hot", "LRS"),
    ]
    for n, (cname, tier, repl) in enumerate(containers, start=1):
        _, acc, loc, _ = rng.choice(vnets)
        env = ENV_SUFFIX[BUSINESS_UNITS[acc][2]]
        slug = "".join(ch for ch in BUSINESS_UNITS[acc][0].lower() if ch.isalnum())
        size = round(rng.uniform(20, 3500) if tier == "Archive" else rng.uniform(1, 800), 1)
        c.execute(
            "INSERT INTO blob_storage VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (f"blob-{n:04d}", cname, f"st{slug[:10]}{env}{n:02d}", acc, "Azure", "Storage", loc,
             "Archived" if tier == "Archive" and rng.random() < 0.5 else "Available", tier, repl, size,
             int(size * rng.uniform(600, 7000)), _rand_date(rng, "2021-10-01", "2026-09-30")),
        )
    conn.commit()


# ------------------------------------------------------------------ driver
def _create(path, schema, seeder=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(schema)
        if seeder:
            seeder(conn)
        conn.commit()
    except Exception:
        conn.close()
        if os.path.exists(path):
            os.remove(path)  # never leave a half-built database behind
        raise
    conn.close()


def initialize_all(data_dir=None, reset=False, log=print):
    """Create any database file that is missing. Returns a status dict."""
    data_dir = os.path.abspath(data_dir or Config.DATA_DIR)
    os.makedirs(data_dir, exist_ok=True)
    plan = [
        ("aws", "aws.db", AWS_SCHEMA, seed_aws),
        ("azure", "azure.db", AZURE_SCHEMA, seed_azure),
        ("history", "history.db", HISTORY_SCHEMA, None),
    ]
    result = {}
    for key, filename, schema, seeder in plan:
        path = os.path.join(data_dir, filename)
        if os.path.exists(path) and not reset:
            result[key] = "exists"
            log(f"[init] {filename}: already present - left untouched")
            continue
        if os.path.exists(path):
            os.remove(path)
        _create(path, schema, seeder)
        result[key] = "created"
        log(f"[init] {filename}: created{' and seeded' if seeder else ''}")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Create the local SQLite databases.")
    parser.add_argument("--reset", action="store_true",
                        help="DELETE and rebuild all databases (including query history).")
    parser.add_argument("--data-dir", default=None, help="Override the data directory.")
    args = parser.parse_args()
    initialize_all(args.data_dir, reset=args.reset)
