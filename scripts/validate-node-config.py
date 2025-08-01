#!/usr/bin/env python3

"""
Node configuration validator for Time Machine Storage API
Usage: python validate-node-config.py <config-file>
"""

import json
import sys
import argparse
from typing import Dict, Any

def validate_node_config(config: Dict[str, Any]) -> bool:
    """Validate node configuration structure and values"""
    
    if not isinstance(config, dict):
        print("❌ Configuration must be a JSON object")
        return False
    
    if len(config) == 0:
        print("❌ Configuration cannot be empty")
        return False
    
    required_fields = ["hostname", "max_users"]
    
    for node_id, node_config in config.items():
        print(f"📍 Validating node: {node_id}")
        
        if not isinstance(node_config, dict):
            print(f"❌ Node {node_id} configuration must be an object")
            return False
        
        # Check required fields
        for field in required_fields:
            if field not in node_config:
                print(f"❌ Node {node_id} missing required field: {field}")
                return False
        
        # Validate hostname
        hostname = node_config["hostname"]
        if not isinstance(hostname, str) or len(hostname.strip()) == 0:
            print(f"❌ Node {node_id} hostname must be a non-empty string")
            return False
        
        # Validate max_users
        max_users = node_config["max_users"]
        if not isinstance(max_users, int) or max_users <= 0:
            print(f"❌ Node {node_id} max_users must be a positive integer")
            return False
        
        print(f"  ✅ hostname: {hostname}")
        print(f"  ✅ max_users: {max_users:,}")
    
    # Check for duplicate hostnames
    hostnames = [node["hostname"] for node in config.values()]
    if len(hostnames) != len(set(hostnames)):
        print("❌ Duplicate hostname values found")
        return False
    
    total_capacity = sum(node["max_users"] for node in config.values())
    print(f"\n📊 Summary:")
    print(f"  🏷️  Total nodes: {len(config)}")
    print(f"  👥 Total capacity: {total_capacity:,} users")
    print(f"  📈 Average capacity: {total_capacity // len(config):,} users per node")
    
    return True

def main():
    parser = argparse.ArgumentParser(description="Validate Time Machine node configuration")
    parser.add_argument("config_file", help="Path to JSON configuration file")
    parser.add_argument("--quiet", "-q", action="store_true", help="Quiet mode - only show errors")
    
    args = parser.parse_args()
    
    try:
        with open(args.config_file, 'r') as f:
            config = json.load(f)
    except FileNotFoundError:
        print(f"❌ Config file not found: {args.config_file}")
        sys.exit(1)
    except json.JSONDecodeError as e:
        print(f"❌ Invalid JSON in config file: {e}")
        sys.exit(1)
    
    if not args.quiet:
        print(f"🔍 Validating node configuration: {args.config_file}")
        print()
    
    if validate_node_config(config):
        if not args.quiet:
            print("\n✅ Configuration is valid!")
        sys.exit(0)
    else:
        print("\n❌ Configuration validation failed!")
        sys.exit(1)

if __name__ == "__main__":
    main()