"""Built-in sample query library.

Every query here is executed by the automated test-suite (tests/), so none of
them can reference a table or column that does not exist.
"""

SAMPLE_QUERIES = [
    # ---- Required examples A-J (from the project brief) -------------------
    {"id": "A", "category": "Basics", "title": "A. Display all resources", "provider": "all",
     "description": "Every resource from both clouds through the unified 'resources' table.",
     "sql": "SELECT * FROM resources;"},
    {"id": "B", "category": "Basics", "title": "B. Display running resources", "provider": "all",
     "description": "Filter on the normalised status value.",
     "sql": "SELECT *\nFROM resources\nWHERE status = 'running';"},
    {"id": "C", "category": "Basics", "title": "C. Find AWS resources", "provider": "all",
     "description": "Provider filter on the unified table.",
     "sql": "SELECT *\nFROM resources\nWHERE provider = 'AWS';"},
    {"id": "D", "category": "Basics", "title": "D. Find Azure resources", "provider": "all",
     "description": "Provider filter on the unified table.",
     "sql": "SELECT *\nFROM resources\nWHERE provider = 'Azure';"},
    {"id": "E", "category": "Aggregation", "title": "E. Count resources by provider", "provider": "all",
     "description": "GROUP BY with COUNT.",
     "sql": "SELECT provider, COUNT(*) AS total\nFROM resources\nGROUP BY provider;"},
    {"id": "F", "category": "Basics", "title": "F. Find stopped virtual machines", "provider": "all",
     "description": "Azure 'Deallocated' and 'Stopped' are both normalised to 'stopped'.",
     "sql": "SELECT *\nFROM resources\nWHERE resource_type = 'Virtual Machine'\nAND status = 'stopped';"},
    {"id": "G", "category": "Basics", "title": "G. Sort resources by region", "provider": "all",
     "description": "ORDER BY on the native region code.",
     "sql": "SELECT *\nFROM resources\nORDER BY region;"},
    {"id": "H", "category": "Aggregation", "title": "H. Count resources by type", "provider": "all",
     "description": "GROUP BY resource type.",
     "sql": "SELECT resource_type, COUNT(*) AS total\nFROM resources\nGROUP BY resource_type;"},
    {"id": "I", "category": "Cross-database", "title": "I. Cross-database JOIN", "provider": "all",
     "description": "Joins a table in aws.db with a table in azure.db in a single query.",
     "sql": ("SELECT\n    a.instance_id,\n    a.account_id,\n    b.account_name\n"
             "FROM aws.ec2_instances a\nJOIN azure.cloud_accounts b\nON a.account_id = b.account_id;")},
    {"id": "J", "category": "Basics", "title": "J. Find resources with high CPU usage", "provider": "all",
     "description": "Numeric comparison on cpu_usage (percent).",
     "sql": "SELECT *\nFROM resources\nWHERE cpu_usage > 70;"},

    # ---- Conditions --------------------------------------------------------
    {"id": "K", "category": "Filtering", "title": "K. Distinct regions in use", "provider": "all",
     "description": "DISTINCT + ORDER BY.",
     "sql": "SELECT DISTINCT region, provider\nFROM resources\nORDER BY provider, region;"},
    {"id": "L", "category": "Filtering", "title": "L. IN + BETWEEN + AND", "provider": "all",
     "description": "VMs in US East with moderate CPU load.",
     "sql": ("SELECT resource_name, provider, region, cpu_usage\nFROM resources\n"
             "WHERE region IN ('us-east-1', 'eastus')\n  AND cpu_usage BETWEEN 40 AND 80\n"
             "ORDER BY cpu_usage DESC;")},
    {"id": "M", "category": "Filtering", "title": "M. LIKE pattern + OR", "provider": "all",
     "description": "Name pattern matching.",
     "sql": ("SELECT resource_name, provider, resource_type, status\nFROM resources\n"
             "WHERE resource_name LIKE '%prod%' OR resource_name LIKE '%db%'\nORDER BY resource_name\nLIMIT 50;")},
    {"id": "N", "category": "Filtering", "title": "N. IS NULL", "provider": "all",
     "description": "VMs without CPU metrics (not running).",
     "sql": ("SELECT resource_name, provider, status, source_status\nFROM resources\n"
             "WHERE resource_type = 'Virtual Machine' AND cpu_usage IS NULL\nORDER BY provider, resource_name;")},

    # ---- Aggregates --------------------------------------------------------
    {"id": "O", "category": "Aggregation", "title": "O. COUNT / SUM / AVG / MIN / MAX", "provider": "all",
     "description": "All five aggregate functions per provider.",
     "sql": ("SELECT provider,\n       COUNT(*)                AS vm_count,\n       SUM(memory_gb)          AS total_memory_gb,\n"
             "       ROUND(AVG(cpu_usage), 1) AS avg_cpu,\n       MIN(cpu_usage)          AS min_cpu,\n"
             "       MAX(cpu_usage)          AS max_cpu\nFROM compute_instances\nGROUP BY provider;")},
    {"id": "P", "category": "Aggregation", "title": "P. GROUP BY + HAVING", "provider": "all",
     "description": "Regions that hold more than 8 resources.",
     "sql": ("SELECT geography, COUNT(*) AS total\nFROM resources\nGROUP BY geography\n"
             "HAVING COUNT(*) > 8\nORDER BY total DESC;")},
    {"id": "Q", "category": "Aggregation", "title": "Q. Storage by tier", "provider": "all",
     "description": "S3 storage classes and Azure access tiers normalised to hot / cool / archive.",
     "sql": ("SELECT provider, storage_tier, COUNT(*) AS containers, ROUND(SUM(size_gb), 1) AS total_gb\n"
             "FROM storage\nGROUP BY provider, storage_tier\nORDER BY provider, total_gb DESC;")},

    # ---- Joins -------------------------------------------------------------
    {"id": "R", "category": "Joins", "title": "R. INNER JOIN (unified tables)", "provider": "all",
     "description": "Resources enriched with account details.",
     "sql": ("SELECT r.resource_name, r.provider, r.resource_type, a.account_name, a.owner_email\n"
             "FROM resources r\nINNER JOIN cloud_accounts a\n  ON r.account_id = a.account_id AND r.provider = a.provider\n"
             "ORDER BY a.account_name, r.resource_name\nLIMIT 100;")},
    {"id": "S", "category": "Cross-database", "title": "S. LEFT JOIN across databases", "provider": "all",
     "description": "AWS accounts and whether the same business unit also exists in Azure.",
     "sql": ("SELECT a.account_id, a.account_name AS aws_account, b.account_name AS azure_account\n"
             "FROM aws.cloud_accounts a\nLEFT JOIN azure.cloud_accounts b\n  ON a.account_id = b.account_id\nORDER BY a.account_id;")},
    {"id": "T", "category": "Cross-database", "title": "T. RIGHT JOIN across databases", "provider": "all",
     "description": "Azure accounts that have no AWS counterpart show NULL on the AWS side.",
     "sql": ("SELECT a.account_name AS aws_account, b.account_id, b.account_name AS azure_account\n"
             "FROM aws.cloud_accounts a\nRIGHT JOIN azure.cloud_accounts b\n  ON a.account_id = b.account_id\nORDER BY b.account_id;")},
    {"id": "U", "category": "Cross-database", "title": "U. FULL OUTER JOIN across databases", "provider": "all",
     "description": "Complete multi-cloud account map.",
     "sql": ("SELECT COALESCE(a.account_id, b.account_id) AS account_id,\n       a.account_name AS aws_account,\n"
             "       b.account_name AS azure_account\nFROM aws.cloud_accounts a\nFULL OUTER JOIN azure.cloud_accounts b\n"
             "  ON a.account_id = b.account_id\nORDER BY 1;")},
    {"id": "V", "category": "Joins", "title": "V. CROSS JOIN", "provider": "all",
     "description": "Every provider combined with every geography.",
     "sql": ("SELECT p.provider, g.geography\nFROM (SELECT DISTINCT provider FROM resources) p\n"
             "CROSS JOIN (SELECT DISTINCT geography FROM resources) g\nORDER BY p.provider, g.geography;")},
    {"id": "W", "category": "Cross-database", "title": "W. Multiple JOINs", "provider": "all",
     "description": "Three AWS tables plus a lookup into the Azure database in one statement.",
     "sql": ("SELECT i.instance_name, v.vpc_name, c.account_name AS aws_account, z.account_name AS azure_account\n"
             "FROM aws.ec2_instances i\nJOIN aws.vpc_networks v ON i.vpc_id = v.vpc_id\n"
             "JOIN aws.cloud_accounts c ON i.account_id = c.account_id\n"
             "LEFT JOIN azure.cloud_accounts z ON z.account_id = i.account_id\nORDER BY i.instance_name\nLIMIT 100;")},

    # ---- Advanced ----------------------------------------------------------
    {"id": "X", "category": "Advanced", "title": "X. Subquery", "provider": "all",
     "description": "Resources busier than the fleet-wide average CPU.",
     "sql": ("SELECT resource_name, provider, cpu_usage\nFROM resources\n"
             "WHERE cpu_usage > (SELECT AVG(cpu_usage) FROM resources WHERE cpu_usage IS NOT NULL)\nORDER BY cpu_usage DESC;")},
    {"id": "Y", "category": "Advanced", "title": "Y. UNION", "provider": "all",
     "description": "Stopped VMs from the two native tables combined.",
     "sql": ("SELECT instance_name AS vm_name, 'AWS' AS source\nFROM aws.ec2_instances\nWHERE status = 'stopped'\nUNION\n"
             "SELECT vm_name, 'Azure' AS source\nFROM azure.virtual_machines\nWHERE power_state IN ('Stopped', 'Deallocated')\n"
             "ORDER BY source, vm_name;")},
    {"id": "Z", "category": "Advanced", "title": "Z. CTE (WITH)", "provider": "all",
     "description": "Common table expression feeding a final SELECT.",
     "sql": ("WITH provider_totals AS (\n    SELECT provider, resource_type, COUNT(*) AS total\n    FROM resources\n"
             "    GROUP BY provider, resource_type\n)\nSELECT *\nFROM provider_totals\nORDER BY provider, total DESC;")},
    {"id": "AA", "category": "Advanced", "title": "AA. CASE statement", "provider": "all",
     "description": "Classify VMs by CPU load.",
     "sql": ("SELECT resource_name, provider, cpu_usage,\n       CASE WHEN cpu_usage IS NULL THEN 'no data'\n"
             "            WHEN cpu_usage >= 85 THEN 'critical'\n            WHEN cpu_usage >= 70 THEN 'high'\n"
             "            ELSE 'normal' END AS load_level\nFROM compute_instances\nORDER BY cpu_usage DESC;")},

    # ---- Provider-only -----------------------------------------------------
    {"id": "AB", "category": "Provider only", "title": "AB. AWS native table (AWS Only)", "provider": "aws",
     "description": "With 'AWS Only' selected, provider tables can be used without a prefix.",
     "sql": ("SELECT instance_id, instance_name, instance_type, region, status\nFROM ec2_instances\n"
             "WHERE status = 'running'\nORDER BY instance_name;")},
    {"id": "AC", "category": "Provider only", "title": "AC. Azure native table (Azure Only)", "provider": "azure",
     "description": "Azure's own column names: power_state, vm_size, location.",
     "sql": ("SELECT vm_id, vm_name, vm_size, location, power_state\nFROM virtual_machines\n"
             "WHERE power_state = 'Running'\nORDER BY vm_name;")},
]


def list_samples():
    return SAMPLE_QUERIES
