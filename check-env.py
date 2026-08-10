"""Environment completeness check script"""
import sys
import subprocess
import os

def check(cmd, description):
    """Execute check command and report result"""
    try:
        result = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=10)
        ok = result.returncode == 0
        print(f"  {'✅' if ok else '❌'} {description}")
        if not ok:
            print(f"     Error: {result.stderr[:100]}")
        return ok
    except Exception as e:
        print(f"  ❌ {description}: {str(e)[:80]}")
        return False

print("=" * 60)
print("Environment Check for Financial Report Assistant")
print("=" * 60)

# Hardware
print("\n[Hardware]")
check("nvidia-smi", "NVIDIA GPU Driver")

# Runtime
print("\n[Runtime]")
check("python --version", "Python")
check("node --version", "Node.js")
check("java --version", "Java")

# Infrastructure
print("\n[Infrastructure]")
check("docker ps", "Docker")
check("docker exec finance-redis redis-cli ping", "Redis Container")
check("curl -s http://localhost:9200", "Elasticsearch")
check("curl -s http://localhost:9091/healthz", "Milvus")
check("curl -s http://localhost:7474", "Neo4j")

# Python key dependencies
print("\n[Python Dependencies]")
modules = [
    "torch", "sentence_transformers", "fastapi", "uvicorn",
    "celery", "redis", "elasticsearch", "pymilvus", "neo4j",
    "jinja2", "watchdog", "psutil", "pynvml", "lightrag"
]
for mod in modules:
    check(f'python -c "import {mod}"', f"Python: {mod}")

# GPU availability
print("\n[GPU]")
check(
    'python -c "import torch; assert torch.cuda.is_available(), \\"CUDA not available\\"; print(f\\"GPU: {torch.cuda.get_device_name(0)}, Mem: {torch.cuda.get_device_properties(0).total_mem/1024**3:.1f}GB\\")"',
    "PyTorch CUDA"
)

# DeepSeek API
print("\n[API]")
env_file = "D:/FinancialReport-Assistant/.env"
if os.path.exists(env_file):
    print(f"  ✅ .env file exists")
    for line in open(env_file):
        if line.startswith("DEEPSEEK_API_KEY="):
            key = line.split("=", 1)[1].strip()
            if key and key != "sk-your-deepseek-api-key-here":
                print(f"  ✅ DeepSeek API Key configured")
            else:
                print(f"  ⚠️  DeepSeek API Key not set (using placeholder)")
            break
else:
    print(f"  ❌ .env file NOT FOUND")

# Nginx
print("\n[Web Server]")
check("nginx -v", "Nginx")

# Disk space
print("\n[Disk]")
check(
    'python -c "import shutil; free=shutil.disk_usage(\\"D:\\\\\").free/1024**3; print(f\\"D: {free:.0f}GB free\\"); assert free > 50, \\"< 50GB\\"")',
    "D: drive > 50GB free"
)

print("\n" + "=" * 60)
print("Environment check complete.")
print("=" * 60)
