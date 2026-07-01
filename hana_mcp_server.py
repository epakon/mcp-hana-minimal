#!/usr/bin/env python3
"""
HANA MCP Server
Provides essential database connectivity tools via Model Context Protocol
"""

import asyncio
import logging
import os
from typing import Any, Dict, Optional

from dotenv import load_dotenv
from hdbcli import dbapi
from mcp.server import Server, NotificationOptions
from mcp.server.models import InitializationOptions
from mcp.server.stdio import stdio_server
from mcp.types import (
    CallToolRequest,
    CallToolResult,
    ListToolsRequest,
    ListToolsResult,
    TextContent,
    Tool,
)

# Load environment variables from .env file FIRST
load_dotenv()

# Configure logging with optional file logging
log_level = os.getenv('LOG_LEVEL', 'INFO').upper()
use_file_logging = os.getenv('LOG_FILE', 'false').lower() == 'true'

# Build handlers list based on configuration
handlers = [logging.StreamHandler()]  # Always log to stderr

if use_file_logging:
    log_file = os.path.join(os.path.dirname(__file__), 'hana_mcp_server.log')
    handlers.append(logging.FileHandler(log_file))

logging.basicConfig(
    level=getattr(logging, log_level, logging.INFO),
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=handlers
)
logger = logging.getLogger(__name__)

# Enable native asyncio support for all blocking driver calls
dbapi.set_async_mode(True)

# Create server instance OUTSIDE class for clean decorators
server = Server("hana-mcp")

class HANAMCPServer:
    def __init__(self):
        # Reference the global server
        self.server = server
        self.connection: Optional[dbapi.Connection] = None
        self.cursor: Optional[dbapi.Cursor] = None
        self.connection_params = {
            'address': os.getenv('HANA_HOST', 'localhost'),
            'port': int(os.getenv('HANA_PORT', '00000')),
            'user': os.getenv('HANA_USER', ''),
            'password': os.getenv('HANA_PASSWORD', ''),
            'databasename': os.getenv('HANA_DATABASE', ''),
            'autocommit': True,
            'encrypt': os.getenv('HANA_ENCRYPT', 'false').lower() == 'true',
            'sslValidateCertificate': os.getenv('HANA_VALIDATE_CERT', 'false').lower() == 'true',
            'connectTimeout': 10000  # milliseconds timeout constant
        }
        
        # Store instance reference for decorator functions
        global hana_instance
        hana_instance = self
    
    async def _get_connection(self) -> dbapi.Connection:
        """Get or create database connection"""
        if self.connection is None or not await self._is_connection_alive():
            try:
                self.connection = await dbapi.connect(**self.connection_params)
                logger.info("Connected to HANA database")
            except Exception as e:
                logger.error(f"Failed to connect to HANA: {e}")
                raise
        return self.connection

    async def _is_connection_alive(self) -> bool:
        """Check if connection is still alive using HANA-specific method"""
        if self.connection is None:
            return False
        try:
            if hasattr(self.connection, 'isconnected'):
                return self.connection.isconnected()
            else:
                # Fallback to query test — cursor methods are async in async mode
                cursor = self.connection.cursor()
                await cursor.execute("SELECT 1 FROM DUMMY")
                await cursor.fetchone()
                await cursor.close()
                return True
        except Exception:
            return False
    
    async def list_tools(self, request: ListToolsRequest) -> ListToolsResult:
        """List available tools"""
        tools = [
            Tool(
                name="hana_execute_query",
                description="Execute a custom SQL query against the HANA database",
                inputSchema={
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "The SQL query to execute"
                        },
                        "parameters": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Optional parameters for the query (for prepared statements)"
                        },
                        "max_rows": {
                            "type": "integer",
                            "description": "If set, fetch at most this many rows and indicate if the result was truncated. Default fetches all rows."
                        }
                    },
                    "required": ["query"]
                }
            ),
            Tool(
                name="hana_show_config",
                description="Show the HANA database configuration",
                inputSchema={
                    "type": "object",
                    "properties": {}
                }
            ),
            Tool(
                name="hana_test_connection",
                description="Test connection to HANA database",
                inputSchema={
                    "type": "object",
                    "properties": {}
                }
            ),
            Tool(
                name="hana_cancel_query",
                description="Cancel any currently running query on the connection",
                inputSchema={
                    "type": "object",
                    "properties": {}
                }
            )
        ]
        return ListToolsResult(tools=tools)
    
    async def call_tool(self, request: CallToolRequest) -> CallToolResult:
        """Handle tool calls"""
        try:
            if request.name == "hana_execute_query":
                return await self._execute_query(request.arguments)
            elif request.name == "hana_show_config":
                return await self._show_config(request.arguments)
            elif request.name == "hana_test_connection":
                return await self._test_connection(request.arguments)
            elif request.name == "hana_cancel_query":
                return await self._cancel_query(request.arguments)
            else:
                raise ValueError(f"Unknown tool: {request.name}")
        except Exception as e:
            logger.error(f"Error executing tool {request.name}: {e}")
            return CallToolResult(
                content=[TextContent(type="text", text=f"Error: {str(e)}")],
                isError=True
            )
    
    async def _execute_query(self, args: Dict[str, Any]) -> CallToolResult:
        """Execute a SQL query"""
        query = args.get("query")
        parameters = args.get("parameters", [])
        max_rows = args.get("max_rows")
        
        if not query:
            raise ValueError("Query is required")
        
        conn = await self._get_connection()
        cursor = conn.cursor()
        self.cursor = cursor

        try:
            if parameters:
                await cursor.execute(query, parameters)
            else:
                await cursor.execute(query)

            # Detect result sets by cursor.description rather than query text,
            # so that CTEs (WITH ...), DO BEGIN...END blocks, and other non-SELECT
            # statements that return rows are handled correctly.
            if cursor.description:
                if max_rows is not None:
                    results = await cursor.fetchmany(max_rows)
                    truncated = len(results) == max_rows
                else:
                    results = await cursor.fetchall()
                    truncated = False
                columns = [desc[0] for desc in cursor.description]

                # Format results as table
                if results:
                    result_text = "Results:\n"
                    result_text += " | ".join(columns) + "\n"
                    result_text += "-" * (len(" | ".join(columns))) + "\n"
                    for row in results:
                        result_text += " | ".join(str(cell) if cell is not None else "NULL" for cell in row) + "\n"
                    result_text += f"\n({len(results)} rows returned)"
                    if truncated:
                        result_text += f" — result truncated at {max_rows} rows, more rows may exist"
                else:
                    result_text = "No results returned"
            else:
                # No result set — show affected rows
                affected_rows = cursor.rowcount
                result_text = f"Query executed successfully. Affected rows: {affected_rows}"
            
            # Add HANA-specific performance metrics and warnings
            try:
                perf_info = []
                if hasattr(cursor, 'server_processing_time'):
                    perf_info.append(f"Processing time: {cursor.server_processing_time()} μs")
                if hasattr(cursor, 'server_cpu_time'):
                    perf_info.append(f"CPU time: {cursor.server_cpu_time()} μs")
                if hasattr(cursor, 'server_memory_usage'):
                    perf_info.append(f"Memory usage: {cursor.server_memory_usage()} B")
                if perf_info:
                    result_text += f"\n\nPerformance: {', '.join(perf_info)}"
                
                # Check for warnings
                if hasattr(cursor, 'haswarning') and cursor.haswarning():
                    warning = cursor.getwarning()
                    result_text += f"\n\nWarning: {warning}"
            except Exception:
                # Ignore performance metric errors - not critical
                pass
            
            return CallToolResult(
                content=[TextContent(type="text", text=result_text)]
            )
        finally:
            self.cursor = None
            await cursor.close()
    
    async def _show_config(self, args: Dict[str, Any]) -> CallToolResult:
        """Show database configuration"""
        config_text = "HANA Database Configuration:\n"
        config_text += f"Host: {self.connection_params['address']}\n"
        config_text += f"Port: {self.connection_params['port']}\n"
        config_text += f"User: {self.connection_params['user']}\n"
        config_text += f"Database: {self.connection_params['databasename']}\n"
        config_text += f"Autocommit: {self.connection_params['autocommit']}\n"
        config_text += f"Encrypt: {self.connection_params.get('encrypt', 'Not set')}\n"
        config_text += f"SSL Validate Cert: {self.connection_params.get('sslValidateCertificate', 'Not set')}\n"
        
        # Optional configuration variables
        config_text += f"Connection Timeout: {self.connection_params.get('connectTimeout', 'Not set')} ms\n"
        
        # Environment-based optional settings
        config_text += f"Log Level: {log_level}\n"
        config_text += f"File Logging: {use_file_logging}\n"
        
        # Only check connection status if connection already exists (don't trigger new connection)
        if self.connection is not None:
            config_text += f"Connection Status: {'Connected' if await self._is_connection_alive() else 'Disconnected'}\n"
        else:
            config_text += "Connection Status: Not initialized (will connect on first use)\n"

        # Add HANA-specific connection information if connected
        if self.connection and await self._is_connection_alive():
            try:
                if hasattr(self.connection, 'getaddress'):
                    config_text += f"Connected Address: {self.connection.getaddress()}\n"
                if hasattr(self.connection, 'getautocommit'):
                    config_text += f"Autocommit Mode: {self.connection.getautocommit()}\n"
                if hasattr(self.connection, 'getclientinfo'):
                    client_info = self.connection.getclientinfo()
                    if client_info:
                        config_text += f"Client Info: {client_info}\n"
            except Exception:
                # Ignore errors getting connection info
                pass
        
        # Remove trailing newline
        config_text = config_text.rstrip()
        
        return CallToolResult(
            content=[TextContent(type="text", text=config_text)]
        )
    
    async def _test_connection(self, args: Dict[str, Any]) -> CallToolResult:
        """Test database connection"""
        try:
            conn = await self._get_connection()
            cursor = conn.cursor()
            await cursor.execute("SELECT CURRENT_USER, CURRENT_TIMESTAMP FROM DUMMY")
            result = await cursor.fetchone()
            await cursor.close()
            
            return CallToolResult(
                content=[TextContent(
                    type="text", 
                    text=f"✓ Connection successful!\nUser: {result[0]}\nTimestamp: {result[1]}"
                )]
            )
        except Exception as e:
            return CallToolResult(
                content=[TextContent(type="text", text=f"✗ Connection failed: {str(e)}")],
                isError=True
            )
    
    async def _cancel_query(self, args: Dict[str, Any]) -> CallToolResult:
        """Cancel any currently running query"""
        try:
            if self.connection is None:
                return CallToolResult(
                    content=[TextContent(type="text", text="No active connection to cancel")]
                )

            if hasattr(self.connection, 'cancel'):
                await self.connection.cancel()
                if self.cursor is not None:
                    try:
                        await self.cursor.close()
                    except Exception:
                        pass
                    self.cursor = None
                return CallToolResult(
                    content=[TextContent(type="text", text="✓ Query cancellation requested")]
                )
            else:
                return CallToolResult(
                    content=[TextContent(type="text", text="✗ Cancel method not available on this connection")],
                    isError=True
                )
        except Exception as e:
            return CallToolResult(
                content=[TextContent(type="text", text=f"✗ Cancel failed: {str(e)}")],
                isError=True
            )

# Global instance reference
hana_instance: Optional[HANAMCPServer] = None

# Decorator wrapper functions that delegate to class methods
@server.list_tools()
async def handle_list_tools() -> list[Tool]:
    """Wrapper function with decorator that calls class method"""
    if hana_instance is None:
        raise RuntimeError("HANA server instance not initialized")
    
    # Call the class method and extract tools from ListToolsResult
    result = await hana_instance.list_tools(None)  # Pass None as request
    return result.tools

@server.call_tool()
async def handle_call_tool(name: str, arguments: dict) -> list[TextContent]:
    """Wrapper function with decorator that calls class method"""
    if hana_instance is None:
        raise RuntimeError("HANA server instance not initialized")
    
    # Create a mock request object
    from types import SimpleNamespace
    request = SimpleNamespace(name=name, arguments=arguments)
    
    # Call the class method and extract content from CallToolResult
    result = await hana_instance.call_tool(request)
    return result.content

async def main():
    """Main entry point"""
    try:
        logger.info("=== MCP Server Starting ===")
        hana_server = HANAMCPServer()
        logger.info("=== Server instance created ===")
        
        async with stdio_server() as (read_stream, write_stream):
            logger.info("=== STDIO server ready ===")
            logger.info("=== Starting MCP server run ===")
            await server.run(
                read_stream,
                write_stream,
                InitializationOptions(
                    server_name="hana-mcp",
                    server_version="1.0.0",
                    capabilities=server.get_capabilities(
                        notification_options=NotificationOptions(),
                        experimental_capabilities={}
                    )
                )
            )
            logger.info("=== MCP server run completed ===")
    except Exception as e:
        logger.error(f"=== MCP Server Error: {e} ===")
        import traceback
        logger.error(f"=== Traceback: {traceback.format_exc()} ===")
        raise

if __name__ == "__main__":
    asyncio.run(main())
