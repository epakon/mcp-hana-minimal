# HANA MCP Server

A lightweight Model Context Protocol (MCP) server for SAP HANA database connectivity with only essential tools.

## Features

- **4 Essential Tools**:
  - `hana_execute_query` - Execute any SQL query with performance metrics and warnings
  - `hana_show_config` - Display current connection configuration and live status
  - `hana_test_connection` - Test database connectivity
  - `hana_cancel_query` - Cancel long-running queries

- **Minimal Dependencies**: Only requires `hdbcli` and `mcp`
- **Environment-based Configuration**: Secure credential management
- **Connection Management**: Automatic reconnection and health checks

## Installation

```bash
pip install "git+ssh://git@gitlab.com/booking-com/personal/konstantin.epanov/mcp-hana-minimal.git@main"
```

> To pin a specific released version instead of tracking `main`, replace `@main` with a tag, e.g. `@v1.0.0`.

Then configure your HANA connection details:

```bash
cp .env.example .env
# Edit .env with your HANA credentials
```

## Configuration

Create a `.env` file with your HANA database credentials:

```env
HANA_HOST=your-hana-host.com
HANA_PORT=your-port
HANA_USER=your-username
HANA_PASSWORD=your-password
HANA_DATABASE=your-database
HANA_ENCRYPT=true
HANA_VALIDATE_CERT=false
```

## Usage

### Running the Server

```bash
mcp-hana-minimal
```

### MCP Client Configuration

Add this to your MCP client configuration (e.g., Claude Desktop, Windsurf):

```json
{
  "mcpServers": {
    "hana-mcp-minimal": {
      "command": "mcp-hana-minimal",
      "env": {
        "HANA_HOST": "your-hana-host.com",
        "HANA_PORT": "your-port",
        "HANA_USER": "your-username",
        "HANA_PASSWORD": "your-password",
        "HANA_DATABASE": "your-database",
        "HANA_ENCRYPT": "true",
        "HANA_VALIDATE_CERT": "false"
      }
    }
  }
}
```

## Available Tools

### 1. hana_execute_query
Execute any SQL query against the HANA database.

**Parameters:**
- `query` (required): SQL query to execute
- `parameters` (optional): Array of parameters for prepared statements
- `max_rows` (optional): Integer — fetch at most this many rows; appends a truncation notice if more rows exist. Omit to fetch all rows.

**Examples:**
```sql
-- List all tables
SELECT * FROM SYS.TABLES WHERE SCHEMA_NAME = 'YOUR_SCHEMA'

-- Describe table structure
SELECT * FROM SYS.TABLE_COLUMNS WHERE TABLE_NAME = 'YOUR_TABLE'

-- Custom business query
SELECT COUNT(*) FROM YOUR_SCHEMA.YOUR_TABLE WHERE DATE_COLUMN > '2024-01-01'
```

### 2. hana_show_config
Display current connection configuration and status.

### 3. hana_test_connection
Test if the database connection is working and show current user/timestamp.

### 4. hana_cancel_query
Cancel any currently running query on the connection. Sends an interrupt to the HANA server via `connection.cancel()`, then closes the active cursor. Effective because queries run as native async coroutines, keeping the event loop free to receive the cancel call concurrently.

**Enhanced Features:**
- **Performance Metrics**: Shows server processing time, CPU time, and memory usage for each query
- **Warning Detection**: Displays HANA warnings if any occur
- **Result Truncation**: Use `max_rows` to cap large result sets and avoid flooding the context
- **Live Connection Status**: Real-time connection information in config display
- **SSL/TLS Support**: Secure encrypted connections to HANA database

## Common SQL Queries

The server provides 4 essential tools for comprehensive HANA database management. Here are common SQL queries you might need:

```sql
-- List all schemas
SELECT * FROM SYS.SCHEMAS ORDER BY SCHEMA_NAME;

-- List tables in a schema
SELECT * FROM SYS.TABLES WHERE SCHEMA_NAME = 'YOUR_SCHEMA' ORDER BY TABLE_NAME;

-- Describe table structure
SELECT COLUMN_NAME, DATA_TYPE_NAME, LENGTH, IS_NULLABLE, DEFAULT_VALUE 
FROM SYS.TABLE_COLUMNS 
WHERE TABLE_NAME = 'YOUR_TABLE' AND SCHEMA_NAME = 'YOUR_SCHEMA'
ORDER BY POSITION;

-- List indexes for a table
SELECT * FROM SYS.INDEXES WHERE TABLE_NAME = 'YOUR_TABLE';

-- Show object dependencies
SELECT * FROM SYS.OBJECT_DEPENDENCIES WHERE BASE_OBJECT_NAME = 'YOUR_OBJECT';
```

## Troubleshooting

### Connection Issues
1. Verify HANA host and port are accessible
2. Check credentials in `.env` file
3. Ensure HANA database is running
4. Use `hana_test_connection` tool to diagnose

### MCP Client Issues
1. Verify `mcp-hana-minimal` resolves on `PATH` in the MCP configuration, or use its absolute path
2. Check that all dependencies are installed
3. Ensure environment variables are properly set

## Security Notes

- Never commit `.env` files to version control
- Use environment variables for credentials
- Consider using HANA SSL/encryption for production
- Limit database user permissions as needed

## License

[GNU General Public License v3.0](LICENSE). Forks and redistributed modified versions must be released under the same license, with source code made available to recipients.

Note: this project depends on `hdbcli`, SAP's official HANA Python client, which is distributed under the proprietary SAP Developer License Agreement (not open source) — installed separately by end users via `pip install hdbcli`, and never bundled/redistributed by this repository.
