# HANA MCP Server Implementation Specification
*Reverse-engineered from existing `src/mcp_hana_minimal/server.py` code*

## Project Overview
Implement a Model Context Protocol (MCP) server that provides SAP HANA database connectivity tools. The server uses the `mcp` 2.0 SDK's constructor-callback architecture combined with class-based organization for maintainable, production-ready code.

## PART 1: MCP SERVER FUNCTIONALITY
## 1.1 Core MCP Architecture

### Server Setup and Configuration
- Requires `mcp>=2.0.0` — the pre-2.0 SDK exposed `@server.list_tools()`/`@server.call_tool()` decorators on `Server`; 2.0 removed them in favor of constructor callbacks (`on_list_tools`, `on_call_tool`)
- Construct the **global MCP Server instance** named `"hana-mcp"` outside any class, but only once its callback functions (`handle_list_tools`, `handle_call_tool`) are defined, since they're passed in at construction time
- Use the **low-level MCP server approach** (`mcp.server.lowlevel.Server` via the `mcp.server` re-export) for full protocol control
- Import required MCP types: `CallToolRequestParams`, `CallToolResult`, `ListToolsResult`, `PaginatedRequestParams`, `TextContent`, `Tool`
- Import MCP server components: `Server`, `NotificationOptions`, `InitializationOptions`, `stdio_server`
- Call `dbapi.set_async_mode(True)` **before** creating the server instance — this enables native coroutines for all blocking driver methods (`connect`, `execute`, `fetchall`, `fetchone`, `cancel`, `close`, etc.) so the event loop is never blocked

### Callback + Class Pattern
- Create **handler callback functions** (`handle_list_tools`, `handle_call_tool`) with signature `(ctx, params) -> ListToolsResult/CallToolResult`, passed to `Server(...)` as `on_list_tools`/`on_call_tool` keyword arguments
- Store a **global instance reference** (`hana_instance`) to enable callback access to class methods
- Implement **delegation pattern** where callbacks call corresponding class methods, passing `params` straight through (no request-object shimming needed — `params` already carries `.name`/`.arguments` for call_tool and is `PaginatedRequestParams | None` for list_tools)

### Environment and Logging Setup
- Load environment variables using `load_dotenv()` **before any configuration**
- Implement **conditional file logging** based on `LOG_FILE` environment variable
- Always include **stderr logging** for real-time monitoring
- Use logging format: `'%(asctime)s - %(name)s - %(levelname)s - %(message)s'`
- Support configurable log levels via `LOG_LEVEL` environment variable
- Generate log filename based on script name (e.g., `hana_mcp_server.log`)

### MCP Protocol Implementation

#### Tool Registration (`on_list_tools` callback)
- `handle_list_tools(ctx, params)` delegates to `HANAMCPServer.list_tools(params)`, which returns a `ListToolsResult` wrapping a list of 4 tools: `hana_execute_query`, `hana_show_config`, `hana_test_connection`, `hana_cancel_query`
- Each tool must have: `name`, `description`, and `inputSchema` (JSON Schema format)
- Use proper JSON Schema validation for tool parameters
- Handle runtime errors if HANA instance is not initialized

#### Tool Execution (`on_call_tool` callback)
- `handle_call_tool(ctx, params)` delegates to `HANAMCPServer.call_tool(params)`, where `params: CallToolRequestParams` carries `.name` and `.arguments` directly — no request-object shimming required
- Returns `CallToolResult` (not a bare `list[TextContent]`) for MCP protocol compliance
- Delegate to class methods and return the resulting `CallToolResult`
- Handle unknown tools with proper error responses

### Server Lifecycle Management

#### Main Entry Point
- Implement async `main()` function as the server entry point
- Log server lifecycle events: "Starting", "Instance created", "STDIO ready", "Starting run"
- Use `stdio_server()` context manager for stdin/stdout communication
- Configure `InitializationOptions` with:
  - `server_name="hana-mcp"`
  - `server_version="1.0.0"`
  - `capabilities=server.get_capabilities()` with `NotificationOptions()` and empty experimental capabilities

#### Error Handling and Logging
- Wrap main execution in try-catch block
- Log detailed error information including full tracebacks
- Use `asyncio.run(main())` for script execution
- Ensure proper cleanup and error propagation

---

# PART 2: HANA DATABASE FUNCTIONALITY

## 2.1 Database Connection Management

### Connection Configuration
- Use **environment variables** for all connection parameters:
  - `HANA_HOST` (default: 'localhost')
  - `HANA_PORT` (default: 00000, convert to int)
  - `HANA_USER` (required, default: empty string)
  - `HANA_PASSWORD` (required, default: empty string)
  - `HANA_DATABASE` (default: '')
  - `HANA_ENCRYPT` (boolean, default: false)
  - `HANA_VALIDATE_CERT` (boolean, default: false)
- Set **fixed connection timeout** to 10000 milliseconds
- Enable **autocommit mode** (set to True)

### Lazy Connection Loading
- Initialize connection as `None` in class constructor
- Implement `async _get_connection()` method that creates connection only when needed
- Use `await dbapi.connect(**connection_params)` for connection creation (native coroutine in async mode)
- Check connection health with `await _is_connection_alive()` before reusing existing connections
- Log successful connections and detailed error information for failures

### Connection Health Monitoring
- Implement `async _is_connection_alive()` method with dual approach:
  - **Primary**: Use HANA's native `isconnected()` method synchronously if available (not affected by async mode)
  - **Fallback**: `await cursor.execute()` + `await cursor.fetchone()` + `await cursor.close()` on a `SELECT 1 FROM DUMMY` test query
- Handle all exceptions gracefully and return boolean status

## 2.2 MCP Tool Implementation

### Class Structure
- Create `HANAMCPServer` class with async methods for each tool
- Store global instance reference in constructor for callback access
- Initialize `self.cursor = None` in constructor to track the active cursor for cancel support
- Implement proper MCP protocol response types (`CallToolResult` with `TextContent`)
- Handle all exceptions and return proper error responses with `isError=True`

### Tool 1: `hana_execute_query`
**Purpose**: Execute any SQL query against HANA database

**Input Schema**:
- `query` (string, required): SQL query to execute
- `parameters` (array of strings, optional): Parameters for prepared statements
- `max_rows` (integer, optional): If set, fetch at most this many rows using `fetchmany(max_rows)` and append a truncation notice if the result was capped; default uses `fetchall()`

**Implementation**:
- Validate query parameter existence
- Get database connection using lazy loading
- Store cursor in `self.cursor` instance attribute before execution to allow cancellation
- Execute query using native async driver calls: `await cursor.execute(query)` — no `run_in_executor` needed since `dbapi.set_async_mode(True)` makes this a coroutine; the event loop stays free to handle concurrent MCP calls (e.g. `hana_cancel_query`)
- After execute, fetch results based on `max_rows`: use `await cursor.fetchall()` by default; if `max_rows` is provided use `await cursor.fetchmany(max_rows)` and append a truncation notice when `len(results) == max_rows` to signal more rows exist
- **Detect result sets using `cursor.description`**, not by inspecting query text — this correctly handles CTEs (`WITH ...`), `DO BEGIN...END` blocks, and other non-SELECT statements that return rows:
  - If `cursor.description` is set: fetch and format results as a table with column headers, row separators, NULL handling, and total row count
  - If `cursor.description` is None: return affected row count
- **HANA-specific enhancements**:
  - Include server processing time (`server_processing_time()` μs), CPU time (`server_cpu_time()` μs), and memory usage (`server_memory_usage()` bytes) if available
  - Display HANA warnings if present
  - Handle performance metric errors gracefully
- In `finally` block: clear `self.cursor = None` then `await cursor.close()`

### Tool 2: `hana_show_config`
**Purpose**: Display complete database configuration

**Input Schema**: Empty object (no parameters)

**Implementation**:
- Display all connection parameters (host, port, user, database, autocommit, encrypt, SSL validation)
- Show optional configuration (connection timeout, log level, file logging status)
- **Connection status logic**:
  - If connection exists: show Connected/Disconnected based on health check
  - If no connection: show "Not initialized (will connect on first use)"
- **HANA-specific connection info** (when connected):
  - Connected address using `getaddress()`
  - Autocommit mode using `getautocommit()`
  - Client information using `getclientinfo()`
- Handle all connection info errors gracefully
- Remove trailing newlines from output

### Tool 3: `hana_test_connection`
**Purpose**: Test database connectivity

**Input Schema**: Empty object (no parameters)

**Implementation**:
- Execute test query: `SELECT CURRENT_USER, CURRENT_TIMESTAMP FROM DUMMY`
- Return success message with current user and timestamp
- Handle connection failures with detailed error messages
- Use proper MCP error responses for failures
- Always close test cursors

### Tool 4: `hana_cancel_query`
**Purpose**: Cancel currently running queries

**Input Schema**: Empty object (no parameters)

**Implementation**:
- Check if active connection exists; return early if not
- Use HANA's native `cancel()` method on the connection if available — `await connection.cancel()` sends an interrupt coroutine to the server
- After `await connection.cancel()`, `await self.cursor.close()` if cursor is set (cursor may be in a broken state post-cancel; swallow any close errors), then clear `self.cursor = None`
- Return error response if cancel method is not supported by the driver
- The cancel is effective because `await cursor.execute()` yields control to the event loop, allowing the cancel tool call to be processed concurrently on the same event loop

## 2.3 Error Handling and Resource Management

### Exception Handling Strategy
- Catch all exceptions in tool methods and return MCP-compliant error responses
- Log detailed error information for debugging
- Never expose sensitive information (passwords, internal paths) in error messages
- Use descriptive error messages for user guidance

### Resource Management
- **Always close database cursors** after use (use try-finally blocks)
- Implement proper connection lifecycle management
- Handle connection failures and automatic reconnection
- Prevent resource leaks through proper cleanup

### Logging Strategy
- Log database connection events (successful connections, failures)
- Log tool execution errors with full context
- Use appropriate log levels (INFO for normal operations, ERROR for failures)
- Never log sensitive information like passwords

## 2.4 Dependencies and Requirements

### Required Python Packages
- `hdbcli` - SAP HANA Python database driver
- `mcp>=2.0.0` - Model Context Protocol Python SDK (2.0's `Server` takes `on_list_tools`/`on_call_tool` constructor callbacks; pre-2.0 releases used `@server.list_tools()`/`@server.call_tool()` decorators instead and are incompatible with this implementation)
- `python-dotenv` - Environment variable loading from .env files
- `asyncio` - Asynchronous programming support
- `logging` - Python standard logging
- `os` - Environment variable access
- `typing` - Type hints support

### Python Version Requirements
- Python 3.11+ for modern async/await and type hint features
- Use proper type hints throughout: `Optional`, `Dict`, `Any`, `List`

## Implementation Notes

### Key Design Decisions
1. **Callback Architecture**: Combines `mcp` 2.0's constructor-callback API with organized class structure
2. **Native Async Driver**: `dbapi.set_async_mode(True)` enables coroutines throughout — no `run_in_executor` wrappers needed
3. **Lazy Loading**: Database connections created only when needed
4. **Environment-First**: All configuration via environment variables for security
5. **MCP Compliance**: Proper protocol implementation with correct response types
6. **Resource Safety**: Always `await cursor.close()` in finally blocks; active cursor tracked on instance for cancel
7. **Error Resilience**: Comprehensive exception handling with user-friendly messages
8. **HANA-Specific**: Leverage HANA's native features (performance metrics, warnings, connection info, native cancel)

### Security Considerations
- Never hardcode credentials or sensitive information
- Use environment variables for all configuration
- Support encrypted connections and certificate validation
- Sanitize error messages to prevent information disclosure
- Implement proper connection timeouts

---

## Summary

This specification provides the complete blueprint for recreating the HANA MCP server with identical functionality, architecture, and behavior.

**The specification is divided into two main blocks as requested:**

1. **MCP Server Functionality** - Protocol handling, constructor callbacks, lifecycle management
2. **HANA Database Functionality** - Connection management, tool implementation, resource handling

You can use this specification to recreate the exact same Python script with all the architectural decisions, implementation details, and behavior patterns preserved.