#!/usr/bin/env python3
"""
Pre-deployment verification script.
Run this on your development machine to check if all files are ready.
"""

import sys
import os
from pathlib import Path

def check_file(path, description):
    """Check if a file exists."""
    if path.exists():
        size = path.stat().st_size
        print(f"✓ {description}: {path.name} ({size} bytes)")
        return True
    else:
        print(f"✗ {description}: {path.name} MISSING")
        return False

def check_syntax(path):
    """Check Python syntax."""
    try:
        with open(path) as f:
            compile(f.read(), path, 'exec')
        return True
    except SyntaxError as e:
        print(f"  ⚠ Syntax error in {path}: {e}")
        return False

def main():
    print("=== WebSocket Bridge Pre-Deployment Check ===\n")
    
    base_dir = Path(__file__).parent
    all_good = True
    
    # Check directory structure
    print("Directory Structure:")
    required_dirs = [
        'bridge',
        'bridge/sources',
        'bridge/protocols',
        'sql',
    ]
    
    for dir_path in required_dirs:
        full_path = base_dir / dir_path
        if full_path.exists() and full_path.is_dir():
            print(f"✓ {dir_path}/")
        else:
            print(f"✗ {dir_path}/ MISSING")
            all_good = False
    
    print()
    
    # Check core files
    print("Core Files:")
    core_files = [
        ('config.yaml', 'Configuration'),
        ('requirements.txt', 'Dependencies'),
        ('README.md', 'Documentation'),
        ('DEPLOY.md', 'Deployment guide'),
        ('deploy.sh', 'Deployment script'),
        ('setup.sh', 'Setup script'),
    ]
    
    for filename, desc in core_files:
        if not check_file(base_dir / filename, desc):
            all_good = False
    
    print()
    
    # Check Python modules
    print("Python Modules:")
    python_files = [
        'bridge/__init__.py',
        'bridge/bridge.py',
        'bridge/config.py',
        'bridge/database.py',
        'bridge/metrics.py',
        'bridge/health.py',
        'bridge/sources/__init__.py',
        'bridge/sources/magnum.py',
        'bridge/sources/basen.py',
        'bridge/protocols/__init__.py',
        'bridge/protocols/tian.py',
    ]
    
    for py_file in python_files:
        full_path = base_dir / py_file
        if check_file(full_path, py_file):
            if not check_syntax(full_path):
                all_good = False
        else:
            all_good = False
    
    print()
    
    # Check SQL scripts
    print("SQL Scripts:")
    sql_files = [
        ('sql/01_setup_timescaledb.sql', 'Database setup'),
        ('sql/02_setup_replication.sql', 'Replication setup'),
    ]
    
    for filename, desc in sql_files:
        if not check_file(base_dir / filename, desc):
            all_good = False
    
    print()
    
    # Check config syntax
    print("Configuration Validation:")
    try:
        import yaml
        config_path = base_dir / 'config.yaml'
        with open(config_path) as f:
            config = yaml.safe_load(f)
        
        # Check required sections
        required_sections = ['websocket', 'database', 'logging', 'health', 'basen', 'magnum', 'metrics']
        for section in required_sections:
            if section in config:
                print(f"✓ Config section: {section}")
            else:
                print(f"✗ Config section missing: {section}")
                all_good = False
        
    except ImportError:
        print("⚠ PyYAML not installed, skipping config validation")
    except Exception as e:
        print(f"✗ Config validation failed: {e}")
        all_good = False
    
    print()
    
    # Summary
    print("="*50)
    if all_good:
        print("✓ All checks passed! Ready to deploy.")
        print()
        print("Next steps:")
        print("1. Transfer to RPi4:")
        print("   rsync -av --progress . jimmy@192.168.1.235:/tmp/websocket-bridge-v2/")
        print()
        print("2. SSH to RPi4 and run:")
        print("   cd /tmp/websocket-bridge-v2")
        print("   sudo bash deploy.sh")
        return 0
    else:
        print("✗ Some checks failed. Fix issues before deploying.")
        return 1

if __name__ == "__main__":
    sys.exit(main())
