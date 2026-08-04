#!/usr/bin/env python3
"""
Simple test script for the HANA MCP Server
Tests basic functionality without MCP protocol
"""

import asyncio
import os
import sys
from mcp_hana_minimal.server import HANAMCPServer
from dotenv import load_dotenv

def test_server():
    """Test server functionality"""
    print("Testing HANA MCP Server")
    print("=" * 40)
    
    # Set test environment variables if not already set
    load_dotenv()
    if not os.getenv('HANA_HOST'):
        print("⚠️  Environment variables not set. Please configure:")
        print("   HANA_HOST, HANA_PORT, HANA_USER, HANA_PASSWORD, HANA_DATABASE")
        print("\nExample:")
        print("   export HANA_HOST=your-hana-host.com")
        print("   export HANA_PORT=00000")
        print("   export HANA_USER=your-user")
        print("   export HANA_PASSWORD=your-password")
        print("   export HANA_DATABASE=your-database")
        return False
    
    try:
        # Create server instance
        server = HANAMCPServer()
        
        # Test 1: Show configuration
        print("\n1. Testing configuration display...")
        
        async def test_config():
            result = await server._show_config({})
            return result
        
        config_result = asyncio.run(test_config())
        print("✓ Configuration loaded successfully")
        print(f"Config: {config_result.content[0].text}")
        
        # Test 2: Test connection
        print("\n2. Testing database connection...")
        
        async def test_connection():
            result = await server._test_connection({})
            return result
        
        connection_result = asyncio.run(test_connection())
        
        if connection_result.isError:
            print(f"✗ Connection failed: {connection_result.content[0].text}")
            return False
        else:
            print("✓ Database connection successful")
        
        # Test 3: Simple query
        print("\n3. Testing query execution...")
        
        async def test_query():
            result = await server._execute_query({
                "query": "SELECT CURRENT_USER, CURRENT_TIMESTAMP FROM DUMMY"
            })
            return result
        
        query_result = asyncio.run(test_query())
        
        if query_result.isError:
            print(f"✗ Query failed: {query_result.content[0].text}")
            return False
        else:
            print("✓ Query execution successful")
        
        print("\n" + "=" * 40)
        print("✅ All tests passed! Server is ready to use.")
        print("\nTo use with MCP clients:")
        print("1. Install dependencies: pip install -r requirements.txt")
        print("2. Add mcp_config.json to your MCP client configuration")
        print("3. Start your MCP client (Claude Desktop, Windsurf, etc.)")
        
        return True
        
    except Exception as e:
        print(f"\n✗ Test failed with error: {str(e)}")
        print("\nTroubleshooting:")
        print("- Check your environment variables")
        print("- Verify HANA database is accessible")
        print("- Ensure hdbcli is properly installed")
        return False

if __name__ == "__main__":
    success = test_server()
    sys.exit(0 if success else 1)
